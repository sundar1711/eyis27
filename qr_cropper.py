import io
from PIL import Image, ImageOps


def _adaptive_binarize(gray_img, scale_w, scale_h):
    """Binarizes grayscale image into 2D boolean array (True = dark module)."""
    px = gray_img.load()
    # Compute local threshold via integral/grid or global Otsu-like midpoint around median
    vals = list(gray_img.getdata())
    vals_sorted = sorted(vals)
    # Use midpoint between 15th and 85th percentile to handle both light & dark screenshots
    low = vals_sorted[int(len(vals_sorted) * 0.15)]
    high = vals_sorted[int(len(vals_sorted) * 0.85)]
    thresh = (low + high) * 0.5
    if high - low < 30:
        thresh = 128

    grid = [[False] * scale_w for _ in range(scale_h)]
    for y in range(scale_h):
        row = grid[y]
        for x in range(scale_w):
            row[x] = px[x, y] < thresh
    return grid


def _matches_11311(runs):
    """Checks if 5 consecutive run lengths [D, L, D, L, D] match 1:1:3:1:1."""
    total = sum(runs)
    if total < 10:
        return None
    u = total / 7.0
    tol = max(1.2, u * 0.55)
    if (
        abs(runs[0] - u) <= tol
        and abs(runs[1] - u) <= tol
        and abs(runs[2] - 3.0 * u) <= tol * 1.6
        and abs(runs[3] - u) <= tol
        and abs(runs[4] - u) <= tol
        and runs[2] > runs[0] * 1.8
        and runs[2] > runs[4] * 1.8
    ):
        return u
    return None


def _check_vertical_11311(grid, cx, cy, h):
    """Verifies vertical 1:1:3:1:1 pattern centered near (cx, cy)."""
    if not grid[cy][cx]:
        return None
    # Walk up/down through center dark run
    top = cy
    while top > 0 and grid[top - 1][cx]:
        top -= 1
    bot = cy
    while bot < h - 1 and grid[bot + 1][cx]:
        bot += 1
    d3 = bot - top + 1

    # Walk up for L1, D1
    p = top - 1
    l1 = 0
    while p >= 0 and not grid[p][cx]:
        l1 += 1
        p -= 1
    d1 = 0
    while p >= 0 and grid[p][cx]:
        d1 += 1
        p -= 1

    # Walk down for L2, D2
    p = bot + 1
    l2 = 0
    while p < h and not grid[p][cx]:
        l2 += 1
        p += 1
    d2 = 0
    while p < h and grid[p][cx]:
        d2 += 1
        p += 1

    if d1 == 0 or l1 == 0 or l2 == 0 or d2 == 0:
        return None
    u = _matches_11311([d1, l1, d3, l2, d2])
    if u is None:
        return None
    v_center = (top + bot) / 2.0
    return v_center, u


def detect_qr_crop_box(img):
    """
    Detects the tight square crop box (left, top, right, bottom) containing ONLY the QR code.
    Works on clean QR images as well as full GPay / PhonePe / Paytm payment screenshots.
    """
    rgb = ImageOps.exif_transpose(img).convert("RGB")
    orig_w, orig_h = rgb.size

    max_dim = 480
    scale = min(1.0, max_dim / float(max(orig_w, orig_h)))
    sw = max(40, int(round(orig_w * scale)))
    sh = max(40, int(round(orig_h * scale)))
    small_gray = rgb.resize((sw, sh), Image.Resampling.BILINEAR).convert("L")
    grid = _adaptive_binarize(small_gray, sw, sh)

    candidates = []
    for y in range(2, sh - 2, 2):
        row = grid[y]
        # Build RLE for row
        runs = []
        cur_val = row[0]
        start_x = 0
        for x in range(1, sw):
            if row[x] != cur_val:
                runs.append((cur_val, start_x, x - 1, x - start_x))
                cur_val = row[x]
                start_x = x
        runs.append((cur_val, start_x, sw - 1, sw - start_x))

        for i in range(len(runs) - 4):
            if not runs[i][0]:  # must start with Dark
                continue
            lengths = [runs[i + k][3] for k in range(5)]
            uh = _matches_11311(lengths)
            if uh is None:
                continue
            cx = int(round((runs[i + 2][1] + runs[i + 2][2]) / 2.0))
            v_res = _check_vertical_11311(grid, cx, y, sh)
            if v_res is None:
                continue
            cy_f, uv = v_res
            if abs(uh - uv) <= max(2.0, 0.5 * max(uh, uv)):
                u = (uh + uv) / 2.0
                candidates.append((cx / scale, cy_f / scale, u / scale))

    if len(candidates) >= 3:
        # Cluster candidates within distance 3*u
        clusters = []
        for cx, cy, u in candidates:
            placed = False
            for cl in clusters:
                ax, ay, au, cnt = cl
                if abs(cx - ax) < 3.5 * au and abs(cy - ay) < 3.5 * au:
                    nc = cnt + 1
                    cl[0] = (ax * cnt + cx) / nc
                    cl[1] = (ay * cnt + cy) / nc
                    cl[2] = (au * cnt + u) / nc
                    cl[3] = nc
                    placed = True
                    break
            if not placed:
                clusters.append([cx, cy, u, 1])

        # Keep top clusters with consistent module size
        clusters.sort(key=lambda c: c[3], reverse=True)
        # Filter clusters whose module size is close to top cluster
        if len(clusters) >= 3:
            ref_u = clusters[0][2]
            valid = [c for c in clusters if 0.55 * ref_u <= c[2] <= 1.65 * ref_u]
            if len(valid) >= 3:
                # Pick best 3+ finder centers
                # Usually there are exactly 3 main finder patterns
                top_f = valid[:4]
                # Check if 3 form a roughly right-angled / square corner cluster
                xs = [c[0] for c in top_f[:3]]
                ys = [c[1] for c in top_f[:3]]
                us = [c[2] for c in top_f[:3]]
                avg_u = sum(us) / len(us)
                # Each finder center is 3.5 modules inside the outer edge of the QR code
                pad = 3.7 * avg_u
                left = max(0, int(round(min(xs) - pad)))
                top = max(0, int(round(min(ys) - pad)))
                right = min(orig_w, int(round(max(xs) + pad)))
                bottom = min(orig_h, int(round(max(ys) + pad)))

                bw = right - left
                bh = bottom - top
                side = max(bw, bh)
                if side > 30:
                    cx_box = (left + right) / 2.0
                    cy_box = (top + bottom) / 2.0
                    left = max(0, int(round(cx_box - side / 2.0)))
                    top = max(0, int(round(cy_box - side / 2.0)))
                    right = min(orig_w, left + int(round(side)))
                    bottom = min(orig_h, top + int(round(side)))
                    return (left, top, right, bottom), True

    # Fallback: trim uniform light/dark outer borders to tightest non-uniform square
    gray_full = rgb.convert("L")
    # Sample corner pixel as background
    bg_samples = [
        gray_full.getpixel((2, 2)),
        gray_full.getpixel((orig_w - 3, 2)),
        gray_full.getpixel((2, orig_h - 3)),
        gray_full.getpixel((orig_w - 3, orig_h - 3)),
    ]
    bg_mean = sum(bg_samples) / 4.0
    diff = gray_full.point(lambda p: 255 if abs(p - bg_mean) > 28 else 0)
    bbox = diff.getbbox()
    if bbox:
        l, t, r, b = bbox
        bw, bh = r - l, b - t
        side = min(bw, bh) if (bw > bh * 1.4 or bh > bw * 1.4) else max(bw, bh)
        cx_box = (l + r) / 2.0
        cy_box = (t + b) / 2.0
        l = max(0, int(round(cx_box - side / 2.0)))
        t = max(0, int(round(cy_box - side / 2.0)))
        r = min(orig_w, l + int(round(side)))
        b = min(orig_h, t + int(round(side)))
        return (l, t, r, b), False

    side = min(orig_w, orig_h)
    l = (orig_w - side) // 2
    t = (orig_h - side) // 2
    return (l, t, l + side, t + side), False


def crop_qr_image(file_bytes, crop_rect=None, output_size=512):
    """
    Crops an uploaded QR image using explicit crop_rect (left, top, right, bottom)
    or automatic QR finder-pattern detection, and places it cleanly on a crisp
    white quiet-zone square PNG showing ONLY the QR code.
    """
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(file_bytes))).convert("RGB")
    w, h = img.size

    if crop_rect is not None:
        l, t, r, b = [int(round(v)) for v in crop_rect]
        l = max(0, min(l, w - 10))
        t = max(0, min(t, h - 10))
        r = max(l + 10, min(r, w))
        b = max(t + 10, min(b, h))
        detected = True
    else:
        (l, t, r, b), detected = detect_qr_crop_box(img)

    cropped = img.crop((l, t, r, b))
    cw, ch = cropped.size
    side = max(cw, ch)
    quiet_pad = max(12, int(round(side * 0.045)))
    canvas_side = side + 2 * quiet_pad
    canvas = Image.new("RGB", (canvas_side, canvas_side), (255, 255, 255))
    canvas.paste(cropped, ((canvas_side - cw) // 2, (canvas_side - ch) // 2))

    resampler = Image.Resampling.NEAREST if canvas_side < output_size else Image.Resampling.LANCZOS
    final_img = canvas.resize((output_size, output_size), resampler)

    out_buf = io.BytesIO()
    final_img.save(out_buf, format="PNG", optimize=True)
    out_buf.seek(0)
    return out_buf, (l, t, r, b), detected
