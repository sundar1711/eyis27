import io
import os
import re
from PIL import Image, ImageDraw, ImageFont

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


def generate_demo_payment_screenshot(upi_id="vhnsnit.eyis27@okaxis", amount=236):
    """
    Generates a clean GPay-style demo payment receipt PNG showing the college UPI ID,
    Rs. 236 amount, masked personal details, and clearly highlighted UPI Ref / Transaction IDs.
    """
    W, H = 540, 900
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

    f_amount = _load_font(60, bold=True)
    f_title = _load_font(20, bold=True)
    f_sub = _load_font(17, bold=False)
    f_card_head = _load_font(19, bold=True)
    f_label = _load_font(15, bold=False)
    f_val_bold = _load_font(18, bold=True)
    f_val = _load_font(16, bold=False)
    f_small = _load_font(13, bold=False)
    f_badge = _load_font(13, bold=True)

    # Top Navigation Bar
    draw.line([(26, 42), (44, 42)], fill=text_dark, width=3)
    draw.line([(26, 42), (34, 34)], fill=text_dark, width=3)
    draw.line([(26, 42), (34, 50)], fill=text_dark, width=3)

    # DEMO SAMPLE badge on top right
    badge_rect = (W - 166, 26, W - 54, 54)
    draw.rounded_rectangle(badge_rect, radius=14, fill=(254, 243, 199), outline=(245, 158, 11), width=2)
    _draw_centered_text(draw, (badge_rect[0] + badge_rect[2]) / 2, 31, "DEMO SAMPLE", f_badge, (146, 64, 14))

    for dy in (33, 41, 49):
        draw.ellipse((W - 34, dy - 2, W - 30, dy + 2), fill=text_dark)

    # Recipient Avatar Circle
    cx = W // 2
    draw.ellipse((cx - 34, 72, cx + 34, 140), fill=gpay_blue)
    _draw_centered_text(draw, cx, 88, "V", _load_font(30, bold=True), (255, 255, 255))

    # Amount
    _draw_centered_text(draw, cx, 152, f"₹{amount}", f_amount, text_dark)

    # Paid to
    _draw_centered_text(draw, cx, 234, "Paid to", f_sub, text_muted)
    _draw_centered_text(draw, cx, 260, "Department of Information Technology, VHNSN College", _load_font(16, bold=True), text_dark)

    # Category pill
    pill_w, pill_h = 220, 36
    pill_rect = (cx - pill_w // 2, 298, cx + pill_w // 2, 298 + pill_h)
    draw.rounded_rectangle(pill_rect, radius=18, fill=card_bg, outline=border_gray, width=1)
    _draw_centered_text(draw, cx, 305, "EYIS-2k'27 Registration", f_sub, text_dark)

    # Main White Receipt Card
    card_rect = (26, 356, W - 26, 744)
    draw.rounded_rectangle(card_rect, radius=16, fill=card_bg, outline=border_gray, width=2)

    # Card Header: Green check + Paid amount
    draw.ellipse((46, 378, 76, 408), fill=green_ok)
    draw.line([(54, 393), (59, 399), (69, 386)], fill=(255, 255, 255), width=3)
    draw.text((90, 374), f"Paid ₹{amount}", font=f_card_head, fill=text_dark)
    draw.text((90, 399), "Sample Date • 10:30 am", font=f_label, fill=text_muted)

    # Chevron down on right
    draw.line([(W - 64, 389), (W - 56, 397), (W - 48, 389)], fill=text_muted, width=2)

    # Divider
    draw.line([(26, 434), (W - 26, 434)], fill=border_gray, width=1)

    # Highlight Box 1: UPI Transaction ID / Ref No.
    draw.rounded_rectangle((42, 448, W - 42, 514), radius=10, fill=highlight_bg, outline=highlight_border, width=1)
    draw.text((54, 455), "UPI Transaction ID / Ref No.", font=f_label, fill=gpay_blue)
    draw.text((54, 478), "408519283746", font=f_val_bold, fill=text_dark)
    # "CLEARLY VISIBLE" tag inside highlight box
    tag1 = (W - 178, 466, W - 54, 494)
    draw.rounded_rectangle(tag1, radius=10, fill=(220, 252, 231), outline=(34, 197, 94), width=1)
    _draw_centered_text(draw, (tag1[0] + tag1[2]) / 2, 472, "MUST BE CLEAR", _load_font(12, bold=True), (21, 128, 61))

    # To: College UPI ID (and masked bank details)
    draw.text((48, 526), "To: Department of Information Technology, VHNSN College", font=f_label, fill=text_muted)
    draw.text((48, 548), f"UPI ID: {upi_id}", font=f_val_bold, fill=text_dark)
    draw.text((48, 572), "A/c: •••• •••• (Hidden)", font=f_small, fill=text_muted)

    # From: Masked important personal details
    draw.text((48, 602), "From: •••••• •••••• (•••• Bank)", font=f_label, fill=text_muted)
    draw.text((48, 624), "••••••@ok••••  (Personal info may be hidden)", font=f_val, fill=text_muted)

    # Highlight Box 2: Google Transaction ID
    draw.rounded_rectangle((42, 656, W - 42, 724), radius=10, fill=highlight_bg, outline=highlight_border, width=1)
    draw.text((54, 663), "Google / App Transaction ID", font=f_label, fill=gpay_blue)
    draw.text((54, 686), "CICAgK92x4LmN", font=f_val_bold, fill=text_dark)
    tag2 = (W - 178, 675, W - 54, 703)
    draw.rounded_rectangle(tag2, radius=10, fill=(220, 252, 231), outline=(34, 197, 94), width=1)
    _draw_centered_text(draw, (tag2[0] + tag2[2]) / 2, 681, "MUST BE CLEAR", _load_font(12, bold=True), (21, 128, 61))

    # Footer Notice
    _draw_centered_text(
        draw, cx, 764,
        "Demo reference only. Upload your real payment screenshot showing",
        f_small, text_muted
    )
    _draw_centered_text(
        draw, cx, 783,
        "UPI Ref No., Transaction ID, Amount (₹236 incl. tax x pax) & College UPI ID.",
        f_small, text_muted
    )

    # Bottom G Pay + Reference pill
    draw.text((40, 834), "G", font=_load_font(22, bold=True), fill=gpay_blue)
    draw.text((62, 834), "Pay", font=_load_font(22, bold=True), fill=text_muted)

    ref_rect = (W - 210, 824, W - 30, 868)
    draw.rounded_rectangle(ref_rect, radius=22, fill=card_bg, outline=gpay_blue, width=2)
    _draw_centered_text(draw, (ref_rect[0] + ref_rect[2]) / 2, 836, "Demo Reference", _load_font(16, bold=True), gpay_blue)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    return buf


if __name__ == "__main__":
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "images")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "demo_payment_screenshot.png")
    with open(out_path, "wb") as f:
        f.write(generate_demo_payment_screenshot().read())
    print("Saved:", out_path)
