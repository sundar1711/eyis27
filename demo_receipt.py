import io
import os
import re
from PIL import Image, ImageDraw, ImageFilter, ImageFont

UPI_ID_REGEX = re.compile(r"\b([a-zA-Z0-9._-]+@[a-zA-Z0-9]{2,})\b")


def extract_upi_id(payment_instructions, default="vhnsnit.eyis27@okaxis"):
    if payment_instructions:
        m = UPI_ID_REGEX.search(payment_instructions)
        if m:
            return m.group(1)
    return default


def _load_font(size, bold=False):
    candidates = (
        [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _draw_centered_text(draw, center_x, y, text, font, fill):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    draw.text((center_x - tw / 2, y), text, font=font, fill=fill)
    return bbox[3] - bbox[1]


def _make_blurred_qr_tile(qr_path, size=116):
    """Loads the uploaded QR image (or generates a fallback QR pattern) and blurs it heavily for demo safety."""
    if qr_path and os.path.exists(qr_path):
        try:
            qr_src = Image.open(qr_path).convert("RGB")
            qr_tile = qr_src.resize((size, size), Image.Resampling.LANCZOS)
            return qr_tile.filter(ImageFilter.GaussianBlur(radius=6.5))
        except Exception:
            pass

    # Fallback synthetic QR-like mosaic if no QR uploaded yet
    tile = Image.new("RGB", (size, size), (255, 255, 255))
    td = ImageDraw.Draw(tile)
    cell = max(6, size // 15)
    for r in range(15):
        for c in range(15):
            in_tl = r < 4 and c < 4
            in_tr = r < 4 and c >= 11
            in_bl = r >= 11 and c < 4
            if in_tl or in_tr or in_bl or ((r * 7 + c * 13) % 3 == 0):
                td.rectangle((c * cell, r * cell, (c + 1) * cell - 1, (r + 1) * cell - 1), fill=(25, 30, 40))
    return tile.filter(ImageFilter.GaussianBlur(radius=5.5))


def _blur_region(img, box, radius=5.0):
    region = img.crop(box).filter(ImageFilter.GaussianBlur(radius=radius))
    img.paste(region, box)


def generate_demo_payment_screenshot(
    upi_id="vhnsnit.eyis27@okaxis",
    amount=236,
    qr_path=None,
    payee_name="VHNSN College (IT Dept)",
):
    """
    Generates a GPay-style demo payment receipt PNG embedding a blurred thumbnail of
    the uploaded payment QR image, blurred/masked sensitive account & UPI info,
    clear DEMO IMAGE labels, and highlighted UPI Ref / Transaction IDs.
    """
    W, H = 540, 1020
    bg_color = (248, 249, 250)
    card_bg = (255, 255, 255)
    text_dark = (32, 33, 36)
    text_muted = (95, 99, 104)
    border_gray = (218, 220, 224)
    gpay_blue = (26, 115, 232)
    green_ok = (24, 128, 56)
    highlight_bg = (232, 240, 254)
    highlight_border = (138, 180, 248)

    img = Image.new("RGB", (W, H), bg_color)
    draw = ImageDraw.Draw(img)

    f_amount = _load_font(56, bold=True)
    f_sub = _load_font(16, bold=False)
    f_card_head = _load_font(19, bold=True)
    f_label = _load_font(15, bold=False)
    f_val_bold = _load_font(18, bold=True)
    f_val = _load_font(15, bold=False)
    f_small = _load_font(13, bold=False)
    f_badge = _load_font(12, bold=True)

    # Top Demo Ribbon
    draw.rectangle((0, 0, W, 28), fill=(254, 243, 199))
    _draw_centered_text(draw, W // 2, 6, "DEMO IMAGE ONLY • SENSITIVE QR & ACCOUNT INFO BLURRED", _load_font(12, bold=True), (146, 64, 14))

    # Top Navigation Bar
    draw.line([(26, 56), (44, 56)], fill=text_dark, width=3)
    draw.line([(26, 56), (34, 48)], fill=text_dark, width=3)
    draw.line([(26, 56), (34, 64)], fill=text_dark, width=3)

    badge_rect = (W - 196, 40, W - 54, 68)
    draw.rounded_rectangle(badge_rect, radius=14, fill=(254, 243, 199), outline=(245, 158, 11), width=2)
    _draw_centered_text(draw, (badge_rect[0] + badge_rect[2]) / 2, 46, "DEMO IMAGE", f_badge, (146, 64, 14))

    for dy in (47, 55, 63):
        draw.ellipse((W - 34, dy - 2, W - 30, dy + 2), fill=text_dark)

    # Recipient Avatar Circle
    cx = W // 2
    draw.ellipse((cx - 30, 74, cx + 30, 134), fill=gpay_blue)
    avatar_ch = (payee_name or "V").strip()[:1].upper() or "V"
    _draw_centered_text(draw, cx, 87, avatar_ch, _load_font(28, bold=True), (255, 255, 255))

    # Amount & Paid to
    _draw_centered_text(draw, cx, 142, f"₹{amount}", f_amount, text_dark)
    _draw_centered_text(draw, cx, 214, "Paid to", f_sub, text_muted)
    _draw_centered_text(draw, cx, 238, "College Official Account (Demo)", _load_font(16, bold=True), text_dark)

    # Blurred QR Scan Preview Card inside GPay Screen
    qr_card = (68, 272, W - 68, 424)
    draw.rounded_rectangle(qr_card, radius=14, fill=card_bg, outline=border_gray, width=1)
    qr_size = 112
    qr_x = qr_card[0] + 16
    qr_y = qr_card[1] + 20
    blurred_qr = _make_blurred_qr_tile(qr_path, size=qr_size)
    draw.rounded_rectangle((qr_x - 4, qr_y - 4, qr_x + qr_size + 4, qr_y + qr_size + 4), radius=8, fill=(248, 250, 252), outline=border_gray, width=1)
    img.paste(blurred_qr, (qr_x, qr_y))
    # Overlay badge over blurred QR
    qr_pill = (qr_x + 8, qr_y + qr_size // 2 - 13, qr_x + qr_size - 8, qr_y + qr_size // 2 + 13)
    draw.rounded_rectangle(qr_pill, radius=10, fill=(15, 23, 42), outline=(255, 255, 255), width=1)
    _draw_centered_text(draw, (qr_pill[0] + qr_pill[2]) / 2, qr_pill[1] + 6, "QR BLURRED", _load_font(11, bold=True), (255, 255, 255))

    info_x = qr_x + qr_size + 18
    draw.text((info_x, qr_y + 8), "Paid via Uploaded QR", font=_load_font(15, bold=True), fill=text_dark)
    draw.text((info_x, qr_y + 33), "EYIS-2k'27 Registration", font=f_small, fill=gpay_blue)
    draw.text((info_x, qr_y + 56), "UPI ID: •••••••@•••", font=f_small, fill=text_muted)
    draw.rounded_rectangle((info_x, qr_y + 80, info_x + 150, qr_y + 104), radius=8, fill=(254, 243, 199), outline=(245, 158, 11), width=1)
    _draw_centered_text(draw, info_x + 75, qr_y + 85, "DEMO QR PREVIEW", _load_font(11, bold=True), (146, 64, 14))

    # Main White Receipt Card
    card_rect = (26, 442, W - 26, 868)
    draw.rounded_rectangle(card_rect, radius=16, fill=card_bg, outline=border_gray, width=2)

    # Card Header: Green check + Paid amount
    draw.ellipse((46, 462, 76, 492), fill=green_ok)
    draw.line([(54, 477), (59, 483), (69, 470)], fill=(255, 255, 255), width=3)
    draw.text((90, 458), f"Paid ₹{amount}", font=f_card_head, fill=text_dark)
    draw.text((90, 483), "Sample Date • 10:30 am • Completed", font=f_label, fill=text_muted)

    # Chevron down on right
    draw.line([(W - 64, 473), (W - 56, 481), (W - 48, 473)], fill=text_muted, width=2)

    # Divider
    draw.line([(26, 516), (W - 26, 516)], fill=border_gray, width=1)

    # Highlight Box 1: UPI Transaction ID / Ref No.
    draw.rounded_rectangle((42, 530, W - 42, 598), radius=10, fill=highlight_bg, outline=highlight_border, width=1)
    draw.text((54, 537), "UPI Transaction ID / Ref No.", font=f_label, fill=gpay_blue)
    draw.text((54, 560), "408519283746", font=f_val_bold, fill=text_dark)
    tag1 = (W - 178, 549, W - 54, 577)
    draw.rounded_rectangle(tag1, radius=10, fill=(220, 252, 231), outline=(34, 197, 94), width=1)
    _draw_centered_text(draw, (tag1[0] + tag1[2]) / 2, 555, "MUST BE CLEAR", _load_font(12, bold=True), (21, 128, 61))

    # To: Blurred / masked sensitive recipient info
    draw.text((48, 612), "To: College Official Account", font=f_label, fill=text_muted)
    masked_upi = (upi_id[:3] + "•••••@" + upi_id.split("@", 1)[1][:2] + "••") if "@" in (upi_id or "") else "••••••@•••"
    draw.text((48, 634), "UPI ID:", font=f_val_bold, fill=text_dark)
    draw.text((118, 634), masked_upi, font=f_val_bold, fill=text_dark)
    _blur_region(img, (114, 632, 286, 658), radius=4.0)
    draw.text((294, 637), "(Blurred Demo)", font=f_small, fill=text_muted)

    draw.text((48, 663), "A/c:", font=f_small, fill=text_muted)
    draw.text((80, 663), "•••• •••• 1234", font=f_small, fill=text_muted)
    _blur_region(img, (76, 661, 188, 682), radius=3.5)
    draw.text((196, 663), "(Sensitive Info Hidden)", font=f_small, fill=text_muted)

    # From: Blurred / masked sender personal details
    draw.text((48, 696), "From:", font=f_label, fill=text_muted)
    draw.text((94, 696), "Sender Name •••• Bank", font=f_label, fill=text_muted)
    _blur_region(img, (90, 694, 272, 718), radius=4.0)
    draw.text((280, 698), "(Hidden)", font=f_small, fill=text_muted)

    draw.text((48, 722), "••••••@ok••••", font=f_val, fill=text_muted)
    _blur_region(img, (45, 720, 174, 743), radius=4.0)
    draw.text((182, 724), "(Personal info blurred/hidden)", font=f_small, fill=text_muted)

    # Highlight Box 2: Google Transaction ID
    draw.rounded_rectangle((42, 760, W - 42, 828), radius=10, fill=highlight_bg, outline=highlight_border, width=1)
    draw.text((54, 767), "Google / App Transaction ID", font=f_label, fill=gpay_blue)
    draw.text((54, 790), "CICAgK92x4LmN", font=f_val_bold, fill=text_dark)
    tag2 = (W - 178, 779, W - 54, 807)
    draw.rounded_rectangle(tag2, radius=10, fill=(220, 252, 231), outline=(34, 197, 94), width=1)
    _draw_centered_text(draw, (tag2[0] + tag2[2]) / 2, 785, "MUST BE CLEAR", _load_font(12, bold=True), (21, 128, 61))

    draw.text((48, 840), "Note: Keep UPI Ref No. & Transaction ID unblurred in your upload.", font=f_small, fill=gpay_blue)

    # Footer Notice
    _draw_centered_text(
        draw, cx, 886,
        "DEMO IMAGE ONLY — QR & sensitive bank details are intentionally blurred.",
        f_small, text_muted
    )
    _draw_centered_text(
        draw, cx, 906,
        f"Upload your real screenshot showing Amount (₹{amount} x pax) & Ref No.",
        f_small, text_muted
    )

    # Bottom G Pay + Demo Image pill
    draw.text((40, 954), "G", font=_load_font(22, bold=True), fill=gpay_blue)
    draw.text((62, 954), "Pay", font=_load_font(22, bold=True), fill=text_muted)

    ref_rect = (W - 210, 944, W - 30, 988)
    draw.rounded_rectangle(ref_rect, radius=22, fill=card_bg, outline=gpay_blue, width=2)
    _draw_centered_text(draw, (ref_rect[0] + ref_rect[2]) / 2, 956, "Demo Image Only", _load_font(16, bold=True), gpay_blue)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    return buf


if __name__ == "__main__":
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "images")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "demo_payment_screenshot.png")
    default_qr = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads", "qr", "payment_qr.png")
    with open(out_path, "wb") as f:
        f.write(generate_demo_payment_screenshot(qr_path=default_qr if os.path.exists(default_qr) else None).read())
    print("Saved:", out_path)
