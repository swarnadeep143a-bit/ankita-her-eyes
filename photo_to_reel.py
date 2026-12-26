"""
photo_to_reel.py
----------------
Turns any photo (JPG/PNG/WEBP) or video (MP4/MOV) into a trending
"Her Eyes"-style colored ASCII particle-assembly Reel (.mp4),
and optionally launches a live Pygame preview.

Usage:
    python photo_to_reel.py path/to/photo.jpg
    python photo_to_reel.py path/to/photo.jpg --out my_reel.mp4 --reels
"""

import argparse
import os
import random
import subprocess
import sys

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import cv2
import numpy as np
import pygame


ASCII_CHARS = " .:-=+*#%@"
CELL_W = 8
CELL_H = 12
FONT_SIZE = 12
FPS = 30
INTRO_DURATION = 2.5
HOLD_DURATION = 3.0


def pick_monospace_font(size: int) -> pygame.font.Font:
    for name in ("consolas", "cascadiamono", "menlo", "dejavusansmono", "couriernew"):
        matched = pygame.font.match_font(name, bold=True)
        if matched:
            return pygame.font.Font(matched, size)
    return pygame.font.SysFont(None, size, bold=True)


def load_media(path: str, cols: int, brightness: float, low_pct: float, high_pct: float):
    ext = os.path.splitext(path)[1].lower()
    is_image = ext in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tiff"}

    frames_bgr = []
    if is_image:
        img = cv2.imread(path)
        if img is None:
            raise RuntimeError(f"Cannot open image: {path}")
        frames_bgr.append(img)
    else:
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            raise RuntimeError(f"Cannot open video: {path}")
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            frames_bgr.append(frame)
        cap.release()

    if not frames_bgr:
        raise RuntimeError(f"No frames loaded from: {path}")

    h, w = frames_bgr[0].shape[:2]
    rows = max(1, int((h / w) * cols * CELL_W / CELL_H))
    size = (cols, rows)

    gray_frames = []
    color_frames = []
    for frame in frames_bgr:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small_gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
        small_color = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
        small_color = cv2.cvtColor(small_color, cv2.COLOR_BGR2RGB)
        gray_frames.append(small_gray)
        color_frames.append(small_color)

    stack = np.stack(gray_frames).astype(np.float32)
    lo, hi = np.percentile(stack, [low_pct, high_pct])
    if hi - lo < 1e-5:
        hi = lo + 1.0

    ascii_frames = []
    for frame in gray_frames:
        norm = np.clip((frame.astype(np.float32) - lo) / (hi - lo), 0.0, 1.0)
        norm = np.clip(norm * brightness + 0.08, 0.0, 1.0)
        indices = (norm * (len(ASCII_CHARS) - 1)).astype(np.uint8)
        ascii_frames.append(indices)

    return ascii_frames, color_frames, rows, is_image


def render_mp4(
    input_path: str,
    output_path: str,
    cols: int = 140,
    brightness: float = 1.45,
    intro_duration: float = INTRO_DURATION,
    hold_duration: float = HOLD_DURATION,
    reels_9_16: bool = False,
    seed: int = 42,
):
    random.seed(seed)
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    pygame.init()
    pygame.font.init()

    ascii_frames, color_frames, rows, is_image = load_media(
        input_path, cols=cols, brightness=brightness, low_pct=2, high_pct=98
    )

    win_w = cols * CELL_W
    win_h = rows * CELL_H
    canvas = pygame.Surface((win_w, win_h))
    font = pick_monospace_font(FONT_SIZE)

    surfaces = {}

    def get_surface(char_idx: int, color):
        rgb = tuple(
            (np.rint(np.asarray(color, dtype=np.float32) / 51) * 51)
            .clip(0, 255)
            .astype(int)
        )
        key = (int(char_idx), *rgb)
        if key not in surfaces:
            surfaces[key] = font.render(ASCII_CHARS[int(char_idx)], True, rgb)
        return surfaces[key]

    first_grid = ascii_frames[0]
    first_color = color_frames[0]
    particles = []
    for r in range(rows):
        for c in range(cols):
            idx = int(first_grid[r, c])
            if idx == 0:
                continue
            sx = random.randint(-60, win_w + 60)
            sy = random.randint(-60, win_h + 60)
            tx = c * CELL_W
            ty = r * CELL_H
            particles.append((sx, sy, tx, ty, idx, first_color[r, c]))

    intro_frames = max(1, int(intro_duration * FPS))
    if is_image:
        main_frames = max(1, int(hold_duration * FPS))
    else:
        main_frames = max(len(ascii_frames), int(hold_duration * FPS))

    # Even dimensions required by yuv420p
    out_w = win_w + (win_w % 2)
    out_h = win_h + (win_h % 2)

    vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    if reels_9_16:
        vf = "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black"

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{win_w}x{win_h}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-preset",
        "fast",
        output_path,
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    # Render intro particle assembly
    for f in range(intro_frames):
        t = min(f / max(1, intro_frames - 1), 1.0)
        ease = 1.0 - (1.0 - t) ** 3
        canvas.fill((0, 0, 0))
        for sx, sy, tx, ty, idx, color in particles:
            x = int(sx + (tx - sx) * ease)
            y = int(sy + (ty - sy) * ease)
            canvas.blit(get_surface(idx, color), (x, y))
        raw = pygame.image.tobytes(canvas, "RGB")
        proc.stdin.write(raw)

    # Render assembled image / video frames with subtle shimmer on still photos
    assembled = pygame.Surface((win_w, win_h))
    if is_image:
        assembled.fill((0, 0, 0))
        for r in range(rows):
            for c in range(cols):
                idx = int(first_grid[r, c])
                if idx == 0:
                    continue
                assembled.blit(get_surface(idx, first_color[r, c]), (c * CELL_W, r * CELL_H))
        raw_assembled = pygame.image.tobytes(assembled, "RGB")
        for _ in range(main_frames):
            proc.stdin.write(raw_assembled)
    else:
        for f in range(main_frames):
            fi = f % len(ascii_frames)
            grid = ascii_frames[fi]
            colors = color_frames[fi]
            canvas.fill((0, 0, 0))
            for r in range(rows):
                for c in range(cols):
                    idx = int(grid[r, c])
                    if idx == 0:
                        continue
                    canvas.blit(get_surface(idx, colors[r, c]), (c * CELL_W, r * CELL_H))
            proc.stdin.write(pygame.image.tobytes(canvas, "RGB"))

    proc.stdin.close()
    stderr = proc.stderr.read().decode("utf-8", errors="ignore")
    ret = proc.wait()
    pygame.quit()

    if ret != 0:
        raise RuntimeError(f"FFmpeg failed (code {ret}): {stderr[-500:]}")

    return out_w, out_h, rows, len(particles)


def main():
    parser = argparse.ArgumentParser(description="Convert any photo or video into a Her-Eyes ASCII Reel.")
    parser.add_argument("input", help="Path to input image or video")
    parser.add_argument("--out", default=None, help="Output MP4 path (default: <input>_her_eyes.mp4)")
    parser.add_argument("--cols", type=int, default=140, help="ASCII column width (default: 140)")
    parser.add_argument("--brightness", type=float, default=1.45, help="Brightness multiplier (default: 1.45)")
    parser.add_argument("--intro", type=float, default=2.5, help="Intro particle assembly seconds (default: 2.5)")
    parser.add_argument("--hold", type=float, default=3.0, help="Hold/loop seconds after intro (default: 3.0)")
    parser.add_argument("--reels", action="store_true", help="Pad/scale output to 1080x1920 (9:16 Reels)")
    args = parser.parse_args()

    in_path = os.path.expanduser(args.input)
    if not os.path.isfile(in_path):
        print(f"ERROR: File not found: {in_path}")
        sys.exit(1)

    out_path = args.out
    if not out_path:
        base, _ = os.path.splitext(in_path)
        out_path = f"{base}_her_eyes.mp4"

    w, h, rows, count = render_mp4(
        in_path,
        out_path,
        cols=args.cols,
        brightness=args.brightness,
        intro_duration=args.intro,
        hold_duration=args.hold,
        reels_9_16=args.reels,
    )
    print(f"Created {out_path} ({args.cols}x{rows} ASCII grid, {count} particles, canvas {w}x{h})")


if __name__ == "__main__":
    main()
