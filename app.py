
import os
import uuid
import json
import sqlite3
import urllib.request
import urllib.parse
from io import BytesIO
from datetime import datetime, timedelta

from flask import (
    Flask, render_template, request,
    redirect, flash, session, send_file
)

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)
from werkzeug.utils import secure_filename

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer,
    Table, TableStyle, HRFlowable
)


app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)
app.permanent_session_lifetime = timedelta(days=30)

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "").strip()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
DELHIVERY_API_TOKEN = os.environ.get("DELHIVERY_API_TOKEN", "").strip()
DELHIVERY_ORIGIN_PIN = os.environ.get("DELHIVERY_ORIGIN_PIN", "855101").strip()
STUDIO_ORIGIN = "Bahadurganj, Bihar, India"

DEFAULT_DELIVERY_RATE = 0.3333
DEFAULT_FRAME_WEIGHT_KG = 1.2

UPLOAD_FOLDER = os.path.join(
    app.root_path, "static", "uploads", "frames"
)
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


# ==========================================
# DATABASE
# ==========================================

def get_db():
    conn = sqlite3.connect(
        os.path.join(app.root_path, "ranbir_studio.db")
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_delivery_settings(conn):
    settings = conn.execute(
        "SELECT * FROM delivery_settings WHERE id=1"
    ).fetchone()

    if settings is None:
        return {
            "rate": DEFAULT_DELIVERY_RATE,
            "frame_weight_kg": DEFAULT_FRAME_WEIGHT_KG
        }

    return {
        "rate": float(settings["rate"]),
        "frame_weight_kg": float(settings["frame_weight_kg"])
    }


# ==========================================
# INVOICE VALIDITY
# ==========================================

def is_invoice_available(confirmed_at):
    if not confirmed_at:
        return False

    try:
        confirmation_date = datetime.strptime(
            confirmed_at, "%Y-%m-%d %H:%M:%S"
        )
        return datetime.now() <= confirmation_date + timedelta(days=30)
    except (ValueError, TypeError):
        return False


# ==========================================
# PDF INVOICE
# ==========================================

def generate_invoice_pdf(order, items, customer, order_type="New"):
    buffer = BytesIO()

    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "InvoiceTitle", parent=styles["Title"],
        fontSize=22, alignment=TA_CENTER,
        textColor=colors.HexColor("#b18a35")
    )

    normal_style = ParagraphStyle(
        "InvoiceNormal", parent=styles["Normal"],
        fontSize=9, leading=13
    )

    right_style = ParagraphStyle(
        "InvoiceRight", parent=normal_style,
        alignment=TA_RIGHT
    )

    heading_style = ParagraphStyle(
        "InvoiceHeading", parent=styles["Heading2"],
        fontSize=11, textColor=colors.HexColor("#9a762c"),
        spaceBefore=12, spaceAfter=6
    )

    story = [
        Paragraph("RANBIR STUDIO", title_style),
        Paragraph(
            "Photo &amp; Framing Lab",
            ParagraphStyle("Sub", parent=normal_style, alignment=TA_CENTER)
        ),
        Paragraph(
            "Customer Support: +91 7492072547",
            ParagraphStyle("Support", parent=normal_style, alignment=TA_CENTER)
        ),
        Spacer(1, 8),
        HRFlowable(width="100%", thickness=1,
                   color=colors.HexColor("#b18a35")),
        Spacer(1, 12),
        Paragraph(
            "INVOICE",
            ParagraphStyle("InvoiceLabel", parent=styles["Heading1"],
                           alignment=TA_CENTER)
        ),
        Paragraph(
            "NON-GST INVOICE",
            ParagraphStyle("NonGST", parent=normal_style,
                           alignment=TA_CENTER)
        ),
        Spacer(1, 15)
    ]

    order_info = [
        [
            Paragraph(f"<b>Invoice / Order No:</b> RS-{order['id']}", normal_style),
            Paragraph(f"<b>Order Date:</b> {order['order_date']}", right_style)
        ],
        [
            Paragraph(f"<b>Payment Status:</b> {order['payment_status']}", normal_style),
            Paragraph(f"<b>Order Status:</b> {order['order_status']}", right_style)
        ]
    ]

    info_table = Table(order_info, colWidths=[85 * mm, 85 * mm])
    info_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f5f1e7")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#d5b15b"))
    ]))
    story.append(info_table)

    story.append(Paragraph("CUSTOMER DETAILS", heading_style))

    if order_type == "New":
        customer_address = (
            f"{order['full_address']}, {order['city']}, "
            f"{order['district']}, {order['state']} - "
            f"{order['pin_code']}, India"
        )
    else:
        customer_address = (
            f"{customer['full_address']}, {customer['city']}, "
            f"{customer['district']}, {customer['state']} - "
            f"{customer['pin_code']}, India"
        )

    customer_data = [
        [Paragraph(f"<b>Name:</b> {customer['full_name']}", normal_style)],
        [Paragraph(f"<b>Mobile:</b> {customer['mobile']}", normal_style)],
        [Paragraph(f"<b>Email:</b> {customer['gmail'] or 'Not provided'}", normal_style)],
        [Paragraph(f"<b>Address:</b> {customer_address}", normal_style)]
    ]

    customer_table = Table(customer_data, colWidths=[170 * mm])
    customer_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fafafa")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6)
    ]))
    story.append(customer_table)

    story.append(Paragraph("ORDER ITEMS", heading_style))

    item_data = [[
        "S.No.", "Frame Name", "Quantity",
        "Price / Piece", "Total"
    ]]

    for index, item in enumerate(items, start=1):
        item_data.append([
            str(index),
            Paragraph(str(item["frame_name"]), normal_style),
            str(item["quantity"]),
            f"Rs. {float(item['price_per_piece']):.2f}",
            f"Rs. {float(item['item_total']):.2f}"
        ])

    item_table = Table(
        item_data,
        colWidths=[13 * mm, 57 * mm, 23 * mm, 37 * mm, 40 * mm],
        repeatRows=1
    )
    item_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d5b15b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#111111")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8)
    ]))
    story.append(item_table)

    story.append(Paragraph("AMOUNT DETAILS", heading_style))

    subtotal = float(order["subtotal"])
    delivery_charge = order["delivery_charge"]
    total_amount = float(order["total_amount"])

    amount_data = [[
        Paragraph("Subtotal", normal_style),
        Paragraph(f"Rs. {subtotal:.2f}", right_style)
    ]]

    if delivery_charge is not None:
        amount_data.append([
            Paragraph("Delivery Charge", normal_style),
            Paragraph(f"Rs. {float(delivery_charge):.2f}", right_style)
        ])
    else:
        amount_data.append([
            Paragraph("Delivery Charge", normal_style),
            Paragraph("Manual Confirmation Required", right_style)
        ])

    amount_data.append([
        Paragraph("<b>Total Amount</b>", normal_style),
        Paragraph(f"<b>Rs. {total_amount:.2f}</b>", right_style)
    ])

    amount_table = Table(amount_data, colWidths=[85 * mm, 85 * mm])
    amount_table.setStyle(TableStyle([
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f5f1e7")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#d5b15b")),
        ("LINEABOVE", (0, -1), (-1, -1), 1, colors.HexColor("#b18a35")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8)
    ]))

    story.extend([
        amount_table,
        Spacer(1, 20),
        Paragraph(
            "Thank you for choosing Ranbir Studio!",
            ParagraphStyle(
                "ThankYou", parent=normal_style,
                alignment=TA_CENTER,
                textColor=colors.HexColor("#9a762c")
            )
        ),
        Spacer(1, 8),
        Paragraph(
            "This is a computer-generated non-GST invoice.",
            ParagraphStyle(
                "Footer", parent=normal_style,
                alignment=TA_CENTER, textColor=colors.grey
            )
        )
    ])

    document.build(story)
    buffer.seek(0)
    return buffer


# ==========================================
# IMAGE FUNCTIONS
# ==========================================

def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def save_frame_image(file):
    if not file or not file.filename:
        return None

    if not allowed_file(file.filename):
        raise ValueError(
            "Only JPG, JPEG, PNG and WEBP images are allowed."
        )

    safe_name = secure_filename(file.filename)

    if "." not in safe_name:
        raise ValueError("Invalid image filename.")

    extension = safe_name.rsplit(".", 1)[1].lower()
    filename = f"{uuid.uuid4().hex}.{extension}"

    file.save(os.path.join(UPLOAD_FOLDER, filename))
    return filename


# ==========================================
# DELIVERY DISTANCE AND CALCULATION
# ==========================================

def get_road_distance_km(destination):
    if not GOOGLE_MAPS_API_KEY:
        return None

    url = "https://routes.googleapis.com/directions/v2:computeRoutes"

    payload = {
        "origin": {"address": STUDIO_ORIGIN},
        "destination": {"address": destination},
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_UNAWARE"
    }

    data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": GOOGLE_MAPS_API_KEY,
            "X-Goog-FieldMask": "routes.distanceMeters"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=12) as response:
            result = json.loads(response.read().decode("utf-8"))

        routes = result.get("routes", [])
        if not routes:
            return None

        distance_meters = routes[0].get("distanceMeters")
        if not distance_meters:
            return None

        return round(distance_meters / 1000, 2)

    except Exception:
        app.logger.exception("Google Maps road distance request failed")
        return None


def calculate_delivery_charge(
    total_quantity, distance_km, rate, frame_weight_kg
):
    estimated_weight = round(
        total_quantity * frame_weight_kg, 2
    )
    delivery_charge = round(
        estimated_weight * distance_km * rate, 2
    )
    return estimated_weight, delivery_charge


# ==========================================
# DATABASE TABLES AND SAFE MIGRATIONS
# ==========================================

def create_table():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            mobile TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            gmail TEXT,
            full_address TEXT NOT NULL,
            state TEXT NOT NULL,
            district TEXT NOT NULL,
            city TEXT NOT NULL,
            pin_code TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            frame_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            price_per_piece REAL NOT NULL,
            total_amount REAL NOT NULL,
            order_date TEXT NOT NULL,
            payment_status TEXT NOT NULL DEFAULT 'Pending',
            order_status TEXT NOT NULL DEFAULT 'Pending',
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS multi_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            order_date TEXT NOT NULL,
            subtotal REAL NOT NULL,
            delivery_charge REAL,
            total_amount REAL NOT NULL,
            distance_km REAL,
            delivery_status TEXT NOT NULL DEFAULT 'Manual Confirmation Required',
            full_address TEXT NOT NULL,
            state TEXT NOT NULL,
            district TEXT NOT NULL,
            city TEXT NOT NULL,
            pin_code TEXT NOT NULL,
            payment_method TEXT NOT NULL DEFAULT 'UPI',
            payment_status TEXT NOT NULL DEFAULT 'Pending',
            order_status TEXT NOT NULL DEFAULT 'Pending',
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        )
    """)

    columns = [
        row["name"]
        for row in conn.execute(
            "PRAGMA table_info(multi_orders)"
        ).fetchall()
    ]

    migrations = {
        "confirmed_at": "TEXT",
        "estimated_weight_kg": "REAL",
        "delivery_rate": "REAL"
    }

    for column_name, column_type in migrations.items():
        if column_name not in columns:
            conn.execute(
                f"ALTER TABLE multi_orders ADD COLUMN {column_name} {column_type}"
            )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            frame_id INTEGER,
            frame_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            price_per_piece REAL NOT NULL,
            item_total REAL NOT NULL,
            FOREIGN KEY (order_id)
                REFERENCES multi_orders(id)
                ON DELETE CASCADE
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS frames (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            frame_name TEXT NOT NULL,
            price REAL NOT NULL,
            image TEXT,
            stock INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'Active'
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS delivery_settings (
            id INTEGER PRIMARY KEY CHECK (id=1),
            rate REAL NOT NULL DEFAULT 0.3333,
            frame_weight_kg REAL NOT NULL DEFAULT 1.2
        )
    """)

    conn.execute("""
        INSERT OR IGNORE INTO delivery_settings
        (id, rate, frame_weight_kg)
        VALUES (1, 0.3333, 1.2)
    """)

    # Only create an admin account when explicit preview credentials are configured.
    # Never expose the repository's former hard-coded default admin login.
    if ADMIN_USERNAME and ADMIN_PASSWORD:
        admin = conn.execute(
            "SELECT id FROM admins WHERE username=?",
            (ADMIN_USERNAME,)
        ).fetchone()

        if admin is None:
            conn.execute("""
                INSERT INTO admins (username, password)
                VALUES (?, ?)
            """, (
                ADMIN_USERNAME,
                generate_password_hash(ADMIN_PASSWORD)
            ))

    conn.commit()
    conn.close()


# ==========================================
# CUSTOMER HOME AND DASHBOARD
# ==========================================

@app.route("/")
def home():
    conn = get_db()
    frames = conn.execute("""
        SELECT id, frame_name, price, image, stock, status
        FROM frames
        WHERE status='Active'
        ORDER BY id DESC
    """).fetchall()
    conn.close()

    return render_template(
        "index.html",
        logged_in=("customer_id" in session),
        frames=frames
    )


@app.route("/dashboard")
def dashboard():
    if "customer_id" not in session:
        return redirect("/login")

    conn = get_db()
    customer = conn.execute(
        "SELECT * FROM customers WHERE id=?",
        (session["customer_id"],)
    ).fetchone()
    conn.close()

    if customer is None:
        session.clear()
        return redirect("/login")

    return render_template(
        "dashboard.html",
        customer_name=customer["full_name"]
    )


@app.route("/my-profile")
def my_profile():
    if "customer_id" not in session:
        return redirect("/login")

    conn = get_db()
    customer = conn.execute(
        "SELECT * FROM customers WHERE id=?",
        (session["customer_id"],)
    ).fetchone()
    conn.close()

    if customer is None:
        session.clear()
        return redirect("/login")

    return render_template("my_profile.html", customer=customer)


@app.route("/my-orders")
def my_orders():
    if "customer_id" not in session:
        return redirect("/login")

    conn = get_db()

    old_orders = conn.execute("""
        SELECT * FROM orders
        WHERE customer_id=?
        ORDER BY id DESC
    """, (session["customer_id"],)).fetchall()

    new_orders = conn.execute("""
        SELECT * FROM multi_orders
        WHERE customer_id=?
        ORDER BY id DESC
    """, (session["customer_id"],)).fetchall()

    orders = []

    for order in old_orders:
        orders.append({
            "id": order["id"],
            "frame_name": order["frame_name"],
            "quantity": order["quantity"],
            "price_per_piece": order["price_per_piece"],
            "total_amount": order["total_amount"],
            "order_date": order["order_date"],
            "payment_status": order["payment_status"],
            "order_status": order["order_status"],
            "delivery_status": "—",
            "order_type": "Old Order",
            "invoice_available": False
        })

    for order in new_orders:
        items = conn.execute("""
            SELECT frame_name, quantity
            FROM order_items
            WHERE order_id=?
        """, (order["id"],)).fetchall()

        frame_names = ", ".join(
            item["frame_name"] for item in items
        )
        total_quantity = sum(
            item["quantity"] for item in items
        )

        orders.append({
            "id": order["id"],
            "frame_name": frame_names,
            "quantity": total_quantity,
            "price_per_piece": (
                order["subtotal"] / total_quantity
                if total_quantity else 0
            ),
            "total_amount": order["total_amount"],
            "order_date": order["order_date"],
            "payment_status": order["payment_status"],
            "order_status": order["order_status"],
            "delivery_status": order["delivery_status"],
            "order_type": "New Order",
            "invoice_available": is_invoice_available(
                order["confirmed_at"]
            )
        })

    conn.close()
    orders.sort(key=lambda x: x["order_date"], reverse=True)

    return render_template("my_orders.html", orders=orders)


# ==========================================
# CUSTOMER REGISTRATION
# ==========================================

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        mobile = request.form.get("mobile", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        gmail = request.form.get("gmail", "").strip()
        full_address = request.form.get("full_address", "").strip()
        state = request.form.get("state", "").strip()
        district = request.form.get("district", "").strip()
        city = request.form.get("city", "").strip()
        pin_code = request.form.get("pin_code", "").strip()

        if not all([
            full_name, mobile, password, confirm_password,
            full_address, state, district, city, pin_code
        ]):
            flash("Please fill all required fields.")
            return redirect("/register")

        if len(mobile) != 10 or not mobile.isdigit():
            flash("Enter a valid mobile number.")
            return redirect("/register")

        if len(password) < 8:
            flash("Password must be at least 8 characters.")
            return redirect("/register")

        if password != confirm_password:
            flash("Passwords do not match.")
            return redirect("/register")

        if len(pin_code) != 6 or not pin_code.isdigit():
            flash("Enter a valid PIN code.")
            return redirect("/register")

        conn = get_db()
        try:
            conn.execute("""
                INSERT INTO customers (
                    full_name, mobile, password, gmail,
                    full_address, state, district, city, pin_code
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                full_name, mobile,
                generate_password_hash(password),
                gmail, full_address, state,
                district, city, pin_code
            ))
            conn.commit()
            flash("Registration successful! Please Login.")
            return redirect("/login")

        except sqlite3.IntegrityError:
            flash("This mobile number is already registered.")
            return redirect("/register")

        finally:
            conn.close()

    return render_template("register.html")


# ==========================================
# CUSTOMER LOGIN
# ==========================================

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        mobile = request.form.get("mobile", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        customer = conn.execute(
            "SELECT * FROM customers WHERE mobile=?",
            (mobile,)
        ).fetchone()
        conn.close()

        if customer and check_password_hash(
            customer["password"], password
        ):
            session.clear()
            session.permanent = True
            session["customer_id"] = customer["id"]
            session["customer_name"] = customer["full_name"]
            return redirect("/dashboard")

        flash("Invalid mobile number or password.")
        return redirect("/login")

    return render_template("login.html")


# ==========================================
# EDIT PROFILE AND PASSWORD
# ==========================================

@app.route("/edit-profile", methods=["GET", "POST"])
def edit_profile():
    if "customer_id" not in session:
        return redirect("/login")

    conn = get_db()

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        gmail = request.form.get("gmail", "").strip()
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        customer = conn.execute(
            "SELECT * FROM customers WHERE id=?",
            (session["customer_id"],)
        ).fetchone()

        if customer is None:
            conn.close()
            session.clear()
            return redirect("/login")

        if not full_name:
            conn.close()
            flash("Name is required.")
            return redirect("/edit-profile")

        if new_password or current_password or confirm_password:
            if not current_password:
                conn.close()
                flash("Enter your current password.")
                return redirect("/edit-profile")

            if not check_password_hash(customer["password"], current_password):
                conn.close()
                flash("Current password is incorrect.")
                return redirect("/edit-profile")

            if len(new_password) < 8:
                conn.close()
                flash("New password must be at least 8 characters.")
                return redirect("/edit-profile")

            if new_password != confirm_password:
                conn.close()
                flash("New passwords do not match.")
                return redirect("/edit-profile")

            conn.execute("""
                UPDATE customers
                SET full_name=?, gmail=?, password=?
                WHERE id=?
            """, (
                full_name, gmail,
                generate_password_hash(new_password),
                session["customer_id"]
            ))
        else:
            conn.execute("""
                UPDATE customers
                SET full_name=?, gmail=?
                WHERE id=?
            """, (full_name, gmail, session["customer_id"]))

        conn.commit()
        conn.close()
        session["customer_name"] = full_name
        flash("Profile updated successfully!")
        return redirect("/dashboard")

    customer = conn.execute(
        "SELECT * FROM customers WHERE id=?",
        (session["customer_id"],)
    ).fetchone()
    conn.close()

    if customer is None:
        session.clear()
        return redirect("/login")

    return render_template("edit_profile.html", customer=customer)


# ==========================================
# CHANGE ADDRESS
# ==========================================

@app.route("/change-address", methods=["GET", "POST"])
def change_address():
    if "customer_id" not in session:
        return redirect("/login")

    conn = get_db()

    if request.method == "POST":
        full_address = request.form.get("full_address", "").strip()
        state = request.form.get("state", "").strip()
        district = request.form.get("district", "").strip()
        city = request.form.get("city", "").strip()
        pin_code = request.form.get("pin_code", "").strip()

        if not all([full_address, state, district, city, pin_code]):
            conn.close()
            flash("Please fill all address fields.")
            return redirect("/change-address")

        if len(pin_code) != 6 or not pin_code.isdigit():
            conn.close()
            flash("Enter a valid 6 digit PIN code.")
            return redirect("/change-address")

        conn.execute("""
            UPDATE customers
            SET full_address=?, state=?, district=?,
                city=?, pin_code=?
            WHERE id=?
        """, (
            full_address, state, district,
            city, pin_code, session["customer_id"]
        ))
        conn.commit()
        conn.close()
        flash("Address updated successfully!")
        return redirect("/dashboard")

    customer = conn.execute(
        "SELECT * FROM customers WHERE id=?",
        (session["customer_id"],)
    ).fetchone()
    conn.close()

    if customer is None:
        session.clear()
        return redirect("/login")

    return render_template("change_address.html", customer=customer)


# ==========================================
# CUSTOMER CART
# ==========================================

@app.route("/add-to-cart", methods=["POST"])
def add_to_cart():
    if "customer_id" not in session:
        flash("Please login before adding frames to cart.")
        return redirect("/login")

    try:
        frame_id = int(request.form.get("frame_id", ""))
        quantity = int(request.form.get("quantity", ""))
        if quantity < 10:
            raise ValueError
    except (ValueError, TypeError):
        flash("Please select a valid quantity.")
        return redirect("/")

    conn = get_db()
    frame = conn.execute("""
        SELECT id, frame_name, price, stock, status
        FROM frames WHERE id=?
    """, (frame_id,)).fetchone()
    conn.close()

    if frame is None or frame["status"] != "Active":
        flash("This frame is currently unavailable.")
        return redirect("/")

    if frame["stock"] < 10:
        flash("OUT OF STOCK")
        return redirect("/")

    cart = session.get("cart", {})
    cart_key = str(frame_id)

    try:
        existing_quantity = int(cart.get(cart_key, 0))
    except (ValueError, TypeError):
        existing_quantity = 0

    new_quantity = existing_quantity + quantity

    if new_quantity > frame["stock"]:
        flash("Cart quantity cannot exceed available stock.")
        return redirect("/")

    cart[cart_key] = new_quantity
    session["cart"] = cart
    session.modified = True

    flash("Frame successfully added to cart!")
    return redirect("/cart")


@app.route("/cart")
def view_cart():
    if "customer_id" not in session:
        flash("Please login to view your cart.")
        return redirect("/login")

    cart = session.get("cart", {})
    cart_items = []
    grand_total = 0

    conn = get_db()

    for frame_id, quantity in cart.items():
        frame = conn.execute("""
            SELECT id, frame_name, price, image, stock, status
            FROM frames WHERE id=?
        """, (frame_id,)).fetchone()

        if frame is None or frame["status"] != "Active":
            continue

        try:
            quantity = int(quantity)
        except (ValueError, TypeError):
            continue

        if quantity < 10:
            continue

        item_total = frame["price"] * quantity
        grand_total += item_total

        cart_items.append({
            "id": frame["id"],
            "frame_name": frame["frame_name"],
            "price": frame["price"],
            "image": frame["image"],
            "stock": frame["stock"],
            "quantity": quantity,
            "item_total": item_total
        })

    conn.close()

    return render_template(
        "cart.html",
        cart_items=cart_items,
        grand_total=grand_total
    )


@app.route("/update-cart/<int:frame_id>", methods=["POST"])
def update_cart(frame_id):
    if "customer_id" not in session:
        return redirect("/login")

    try:
        quantity = int(request.form.get("quantity", ""))
        if quantity < 10:
            raise ValueError
    except (ValueError, TypeError):
        flash("Minimum quantity must be 10.")
        return redirect("/cart")

    conn = get_db()
    frame = conn.execute(
        "SELECT stock, status FROM frames WHERE id=?",
        (frame_id,)
    ).fetchone()
    conn.close()

    if frame is None or frame["status"] != "Active":
        flash("Frame is unavailable.")
        return redirect("/cart")

    if quantity > frame["stock"]:
        flash("Quantity cannot exceed available stock.")
        return redirect("/cart")

    cart = session.get("cart", {})
    cart_key = str(frame_id)

    if cart_key not in cart:
        flash("Frame not found in cart.")
        return redirect("/cart")

    cart[cart_key] = quantity
    session["cart"] = cart
    session.modified = True

    flash("Cart quantity updated.")
    return redirect("/cart")


@app.route("/remove-from-cart/<int:frame_id>", methods=["POST"])
def remove_from_cart(frame_id):
    if "customer_id" not in session:
        return redirect("/login")

    cart = session.get("cart", {})
    cart.pop(str(frame_id), None)
    session["cart"] = cart
    session.modified = True

    flash("Frame removed from cart.")
    return redirect("/cart")


@app.route("/clear-cart", methods=["POST"])
def clear_cart():
    if "customer_id" not in session:
        return redirect("/login")

    session["cart"] = {}
    session.modified = True
    flash("Cart cleared.")
    return redirect("/cart")


# ==========================================
# CHECKOUT CART VALIDATION
# ==========================================

def get_validated_cart(conn):
    cart = session.get("cart", {})

    if not cart:
        return None, "Your cart is empty."

    items = []
    subtotal = 0
    total_quantity = 0

    for frame_id, quantity in cart.items():
        try:
            frame_id = int(frame_id)
            quantity = int(quantity)
        except (ValueError, TypeError):
            return None, "Invalid item found in cart."

        if quantity < 10:
            return None, "Minimum quantity for each frame is 10."

        frame = conn.execute("""
            SELECT id, frame_name, price, stock, status
            FROM frames WHERE id=?
        """, (frame_id,)).fetchone()

        if frame is None or frame["status"] != "Active":
            return None, "A frame in your cart is no longer available."

        if frame["stock"] < 10 or quantity > frame["stock"]:
            return None, (
                f"Available stock for {frame['frame_name']} "
                "is less than the cart quantity."
            )

        item_total = round(frame["price"] * quantity, 2)

        items.append({
            "frame_id": frame["id"],
            "frame_name": frame["frame_name"],
            "quantity": quantity,
            "price_per_piece": frame["price"],
            "item_total": item_total
        })

        subtotal += item_total
        total_quantity += quantity

    return {
        "items": items,
        "subtotal": round(subtotal, 2),
        "total_quantity": total_quantity
    }, None


# ==========================================
# BUILD DELIVERY QUOTE
# ==========================================

def get_delhivery_shipping_charge(destination_pin, chargeable_weight_kg):
    """
    Fetch an estimated Surface/Prepaid rate from Delhivery's production
    invoice-charge API. The token is read only from server environment.
    """
    if not DELHIVERY_API_TOKEN:
        app.logger.error("DELHIVERY_API_TOKEN is not configured")
        return None

    try:
        chargeable_grams = max(1, int(round(chargeable_weight_kg * 1000)))
        params = urllib.parse.urlencode({
            "md": "S",
            "cgm": chargeable_grams,
            "o_pin": DELHIVERY_ORIGIN_PIN,
            "d_pin": destination_pin,
            "ss": "Delivered",
            "pt": "Pre-paid"
        })
        url = (
            "https://track.delhivery.com/api/kinko/v1/invoice/charges/.json?"
            + params
        )
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Token {DELHIVERY_API_TOKEN}",
                "Content-Type": "application/json"
            },
            method="GET"
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))

        records = payload if isinstance(payload, list) else [payload]
        for record in records:
            if not isinstance(record, dict):
                continue
            amount = record.get("total_amount")
            if amount is None:
                amount = record.get("total")
            if amount is not None:
                amount = float(amount)
                if amount >= 0:
                    return round(amount, 2)

        app.logger.error("Delhivery rate response had no total amount: %s", payload)
        return None
    except Exception:
        app.logger.exception("Delhivery shipping rate request failed")
        return None


def build_delivery_quote(conn, cart_data, address):
    if not DELHIVERY_API_TOKEN:
        return None

    settings = get_delivery_settings(conn)
    estimated_weight = round(
        cart_data["total_quantity"] * settings["frame_weight_kg"], 2
    )
    delivery_charge = get_delhivery_shipping_charge(
        address["pin_code"], estimated_weight
    )

    if delivery_charge is None:
        return None

    return {
        "distance_km": None,
        "estimated_weight": estimated_weight,
        "rate": 0,
        "mode": "Surface",
        "delivery_charge": delivery_charge,
        "total_amount": round(cart_data["subtotal"] + delivery_charge, 2)
    }


# ==========================================
# CHECKOUT - AUTOMATIC DELIVERY CALCULATION
# ==========================================

@app.route("/checkout", methods=["GET", "POST"])
def checkout():
    if "customer_id" not in session:
        flash("Please login to checkout.")
        return redirect("/login")

    conn = get_db()

    customer = conn.execute("""
        SELECT * FROM customers WHERE id=?
    """, (session["customer_id"],)).fetchone()

    if customer is None:
        conn.close()
        session.clear()
        return redirect("/login")

    cart_data, error = get_validated_cart(conn)

    if error:
        conn.close()
        flash(error)
        return redirect("/cart")

    # GET: Use the customer's saved address and calculate automatically.
    if request.method == "GET":
        form_address = {
            "full_address": customer["full_address"],
            "state": customer["state"],
            "district": customer["district"],
            "city": customer["city"],
            "pin_code": customer["pin_code"]
        }

        delivery_quote = build_delivery_quote(
            conn, cart_data, form_address
        )

        conn.close()

        return render_template(
            "checkout.html",
            customer=customer,
            cart_items=cart_data["items"],
            subtotal=cart_data["subtotal"],
            total_quantity=cart_data["total_quantity"],
            delivery_quote=delivery_quote,
            delivery_error=(
                None if delivery_quote else
                "Delivery charges could not be calculated. "
                "Please check your Delhivery API token, pickup PIN and destination PIN."
            ),
            form_address=form_address
        )

    # POST: Recalculate using the address submitted by the customer.
    full_address = request.form.get("full_address", "").strip()
    state = request.form.get("state", "").strip()
    district = request.form.get("district", "").strip()
    city = request.form.get("city", "").strip()
    pin_code = request.form.get("pin_code", "").strip()

    form_address = {
        "full_address": full_address,
        "state": state,
        "district": district,
        "city": city,
        "pin_code": pin_code
    }

    if not all([full_address, state, district, city, pin_code]):
        conn.close()
        flash("Please complete all delivery address fields.")
        return redirect("/checkout")

    if len(pin_code) != 6 or not pin_code.isdigit():
        conn.close()
        flash("Enter a valid 6 digit PIN code.")
        return redirect("/checkout")

    delivery_quote = build_delivery_quote(
        conn, cart_data, form_address
    )

    if delivery_quote is None:
        conn.close()

        return render_template(
            "checkout.html",
            customer=customer,
            cart_items=cart_data["items"],
            subtotal=cart_data["subtotal"],
            total_quantity=cart_data["total_quantity"],
            delivery_quote=None,
            delivery_error=(
                "Delivery distance could not be calculated. "
                "Please check Delhivery API access and both PIN codes. "
                "Your order has not been submitted."
            ),
            form_address=form_address
        )

    settings = get_delivery_settings(conn)
    order_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        cursor = conn.execute("""
            INSERT INTO multi_orders (
                customer_id,
                order_date,
                subtotal,
                delivery_charge,
                total_amount,
                distance_km,
                delivery_status,
                full_address,
                state,
                district,
                city,
                pin_code,
                payment_method,
                payment_status,
                order_status,
                estimated_weight_kg,
                delivery_rate
            )
            VALUES (?, ?, ?, ?, ?, ?, 'Calculated',
                    ?, ?, ?, ?, ?, 'UPI', 'Pending', 'Pending', ?, ?)
        """, (
            session["customer_id"],
            order_date,
            cart_data["subtotal"],
            delivery_quote["delivery_charge"],
            delivery_quote["total_amount"],
            delivery_quote["distance_km"],
            full_address,
            state,
            district,
            city,
            pin_code,
            delivery_quote["estimated_weight"],
            0
        ))

        order_id = cursor.lastrowid

        for item in cart_data["items"]:
            conn.execute("""
                INSERT INTO order_items (
                    order_id, frame_id, frame_name,
                    quantity, price_per_piece, item_total
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                order_id,
                item["frame_id"],
                item["frame_name"],
                item["quantity"],
                item["price_per_piece"],
                item["item_total"]
            ))

        conn.commit()

    except Exception:
        conn.rollback()
        app.logger.exception("Could not save customer order")
        conn.close()
        flash("Order could not be saved. Please try again.")
        return redirect("/checkout")

    conn.close()

    # Stock is not deducted until payment is implemented and verified.
    session["cart"] = {}
    session.modified = True

    return redirect(f"/order-success/{order_id}")


# ==========================================
# ORDER SUCCESS
# ==========================================

@app.route("/order-success/<int:order_id>")
def order_success(order_id):
    if "customer_id" not in session:
        return redirect("/login")

    conn = get_db()

    order = conn.execute("""
        SELECT * FROM multi_orders
        WHERE id=? AND customer_id=?
    """, (order_id, session["customer_id"])).fetchone()

    if order is None:
        conn.close()
        flash("Order not found.")
        return redirect("/my-orders")

    items = conn.execute("""
        SELECT * FROM order_items WHERE order_id=?
    """, (order_id,)).fetchall()

    conn.close()

    return render_template(
        "order_success.html",
        order=order,
        items=items
    )


# ==========================================
# CUSTOMER DOWNLOAD INVOICE
# ==========================================

@app.route("/download-invoice/<int:order_id>")
def download_invoice(order_id):
    if "customer_id" not in session:
        return redirect("/login")

    conn = get_db()

    order = conn.execute("""
        SELECT * FROM multi_orders
        WHERE id=? AND customer_id=?
    """, (order_id, session["customer_id"])).fetchone()

    if order is None:
        conn.close()
        flash("Invoice order not found.")
        return redirect("/my-orders")

    if (
        order["order_status"] not in [
            "Confirmed", "Processing", "Shipped", "Delivered"
        ]
        or not is_invoice_available(order["confirmed_at"])
    ):
        conn.close()
        flash(
            "Invoice is not available or its 30-day validity has expired."
        )
        return redirect("/my-orders")

    customer = conn.execute("""
        SELECT * FROM customers WHERE id=?
    """, (session["customer_id"],)).fetchone()

    items = conn.execute("""
        SELECT * FROM order_items WHERE order_id=?
    """, (order_id,)).fetchall()

    conn.close()

    if customer is None or not items:
        flash("Invoice information is incomplete.")
        return redirect("/my-orders")

    pdf_buffer = generate_invoice_pdf(order, items, customer, "New")

    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"Ranbir_Studio_Invoice_{order_id}.pdf"
    )


# ==========================================
# ADMIN LOGIN
# ==========================================

@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():
    if "admin_id" in session:
        return redirect("/admin-dashboard")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        admin = conn.execute(
            "SELECT * FROM admins WHERE username=?",
            (username,)
        ).fetchone()
        conn.close()

        if admin and check_password_hash(admin["password"], password):
            session.clear()
            session.permanent = True
            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]
            return redirect("/admin-dashboard")

        flash("Invalid admin username or password.")
        return redirect("/admin-login")

    return render_template("admin/admin_login.html")


# ==========================================
# ADMIN DASHBOARD
# ==========================================

@app.route("/admin-dashboard")
def admin_dashboard():
    if "admin_id" not in session:
        return redirect("/admin-login")

    conn = get_db()

    old_total_orders = conn.execute(
        "SELECT COUNT(*) FROM orders"
    ).fetchone()[0]

    new_total_orders = conn.execute(
        "SELECT COUNT(*) FROM multi_orders"
    ).fetchone()[0]

    total_orders = old_total_orders + new_total_orders

    old_sales = conn.execute(
        "SELECT COALESCE(SUM(total_amount), 0) FROM orders"
    ).fetchone()[0]

    new_sales = conn.execute("""
        SELECT COALESCE(SUM(total_amount), 0)
        FROM multi_orders
        WHERE payment_status='Paid'
    """).fetchone()[0]

    total_sales = old_sales + new_sales

    old_pending = conn.execute("""
        SELECT COUNT(*) FROM orders
        WHERE order_status='Pending'
    """).fetchone()[0]

    new_pending = conn.execute("""
        SELECT COUNT(*) FROM multi_orders
        WHERE order_status='Pending'
    """).fetchone()[0]

    pending_orders = old_pending + new_pending

    total_customers = conn.execute(
        "SELECT COUNT(*) FROM customers"
    ).fetchone()[0]

    delivery_settings = get_delivery_settings(conn)
    conn.close()

    return render_template(
        "admin/admin_dashboard.html",
        total_customers=total_customers,
        total_orders=total_orders,
        total_sales=total_sales,
        pending_orders=pending_orders,
        admin_username=session.get("admin_username"),
        delivery_rate=delivery_settings["rate"],
        frame_weight_kg=delivery_settings["frame_weight_kg"]
    )


# ==========================================
# ADMIN DELIVERY SETTINGS
# ==========================================

@app.route("/admin-delivery-settings", methods=["POST"])
def admin_delivery_settings():
    if "admin_id" not in session:
        return redirect("/admin-login")

    try:
        rate = float(request.form.get("rate", ""))
        frame_weight_kg = float(
            request.form.get("frame_weight_kg", "")
        )

        if (
            rate <= 0 or frame_weight_kg <= 0
            or rate > 100 or frame_weight_kg > 100
        ):
            raise ValueError

    except (ValueError, TypeError):
        flash("Please enter valid delivery settings.")
        return redirect("/admin-dashboard")

    conn = get_db()
    conn.execute("""
        UPDATE delivery_settings
        SET rate=?, frame_weight_kg=?
        WHERE id=1
    """, (rate, frame_weight_kg))

    conn.commit()
    conn.close()

    flash("Delivery settings updated successfully!")
    return redirect("/admin-dashboard")


# ==========================================
# ADMIN ORDER MANAGEMENT
# ==========================================

ORDER_STATUSES = [
    "Pending", "Confirmed", "Processing",
    "Shipped", "Delivered"
]


@app.route("/admin-orders")
def admin_orders():
    if "admin_id" not in session:
        return redirect("/admin-login")

    conn = get_db()
    orders = []

    old_orders = conn.execute("""
        SELECT orders.*, customers.full_name, customers.mobile
        FROM orders
        JOIN customers ON customers.id=orders.customer_id
        ORDER BY orders.id DESC
    """).fetchall()

    for order in old_orders:
        orders.append({
            "id": order["id"],
            "order_type": "Old",
            "customer_name": order["full_name"],
            "mobile": order["mobile"],
            "order_date": order["order_date"],
            "total_amount": order["total_amount"],
            "payment_status": order["payment_status"],
            "order_status": order["order_status"],
            "address": None,
            "delivery_charge": None,
            "delivery_status": None,
            "items": [{
                "frame_name": order["frame_name"],
                "quantity": order["quantity"],
                "price_per_piece": order["price_per_piece"],
                "item_total": order["total_amount"]
            }]
        })

    new_orders = conn.execute("""
        SELECT multi_orders.*, customers.full_name, customers.mobile
        FROM multi_orders
        JOIN customers ON customers.id=multi_orders.customer_id
        ORDER BY multi_orders.id DESC
    """).fetchall()

    for order in new_orders:
        items = conn.execute("""
            SELECT frame_name, quantity, price_per_piece, item_total
            FROM order_items WHERE order_id=?
        """, (order["id"],)).fetchall()

        orders.append({
            "id": order["id"],
            "order_type": "New",
            "customer_name": order["full_name"],
            "mobile": order["mobile"],
            "order_date": order["order_date"],
            "total_amount": order["total_amount"],
            "payment_status": order["payment_status"],
            "order_status": order["order_status"],
            "address": (
                f"{order['full_address']}, {order['city']}, "
                f"{order['district']}, {order['state']} - "
                f"{order['pin_code']}"
            ),
            "delivery_charge": order["delivery_charge"],
            "delivery_status": order["delivery_status"],
            "items": items
        })

    conn.close()
    orders.sort(key=lambda x: x["order_date"], reverse=True)

    return render_template(
        "admin/admin_orders.html",
        orders=orders,
        order_statuses=ORDER_STATUSES
    )


@app.route(
    "/admin-update-order-status/<order_type>/<int:order_id>",
    methods=["POST"]
)
def admin_update_order_status(order_type, order_id):
    if "admin_id" not in session:
        return redirect("/admin-login")

    new_status = request.form.get("order_status", "").strip()

    if new_status not in ORDER_STATUSES:
        flash("Invalid order status.")
        return redirect("/admin-orders")

    conn = get_db()

    if order_type == "Old":
        result = conn.execute("""
            UPDATE orders SET order_status=? WHERE id=?
        """, (new_status, order_id))

    elif order_type == "New":
        if new_status == "Confirmed":
            result = conn.execute("""
                UPDATE multi_orders
                SET order_status=?,
                    confirmed_at=COALESCE(confirmed_at, ?)
                WHERE id=?
            """, (
                new_status,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                order_id
            ))
        else:
            result = conn.execute("""
                UPDATE multi_orders SET order_status=? WHERE id=?
            """, (new_status, order_id))
    else:
        conn.close()
        flash("Invalid order type.")
        return redirect("/admin-orders")

    conn.commit()
    conn.close()

    if result.rowcount == 0:
        flash("Order not found.")
    else:
        flash("Order status updated successfully!")

    return redirect("/admin-orders")


# ==========================================
# ADMIN DOWNLOAD INVOICE
# ==========================================

@app.route("/admin-download-invoice/<order_type>/<int:order_id>")
def admin_download_invoice(order_type, order_id):
    if "admin_id" not in session:
        return redirect("/admin-login")

    conn = get_db()

    if order_type == "New":
        order = conn.execute(
            "SELECT * FROM multi_orders WHERE id=?",
            (order_id,)
        ).fetchone()

        if order is None:
            conn.close()
            flash("Order not found.")
            return redirect("/admin-orders")

        customer = conn.execute(
            "SELECT * FROM customers WHERE id=?",
            (order["customer_id"],)
        ).fetchone()

        items = conn.execute(
            "SELECT * FROM order_items WHERE order_id=?",
            (order_id,)
        ).fetchall()

    elif order_type == "Old":
        old_order = conn.execute(
            "SELECT * FROM orders WHERE id=?",
            (order_id,)
        ).fetchone()

        if old_order is None:
            conn.close()
            flash("Order not found.")
            return redirect("/admin-orders")

        customer = conn.execute(
            "SELECT * FROM customers WHERE id=?",
            (old_order["customer_id"],)
        ).fetchone()

        order = {
            "id": old_order["id"],
            "order_date": old_order["order_date"],
            "subtotal": old_order["total_amount"],
            "delivery_charge": 0,
            "total_amount": old_order["total_amount"],
            "payment_status": old_order["payment_status"],
            "order_status": old_order["order_status"],
            "full_address": customer["full_address"],
            "city": customer["city"],
            "district": customer["district"],
            "state": customer["state"],
            "pin_code": customer["pin_code"]
        }

        items = [{
            "frame_name": old_order["frame_name"],
            "quantity": old_order["quantity"],
            "price_per_piece": old_order["price_per_piece"],
            "item_total": old_order["total_amount"]
        }]

    else:
        conn.close()
        flash("Invalid order type.")
        return redirect("/admin-orders")

    conn.close()

    if customer is None or not items:
        flash("Invoice information is incomplete.")
        return redirect("/admin-orders")

    pdf_buffer = generate_invoice_pdf(
        order, items, customer, order_type
    )

    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=(
            f"Ranbir_Studio_Invoice_{order_type}_{order_id}.pdf"
        )
    )


# ==========================================
# ADMIN FRAME MANAGEMENT
# ==========================================

@app.route("/admin-frames", methods=["GET", "POST"])
def admin_frames():
    if "admin_id" not in session:
        return redirect("/admin-login")

    if request.method == "POST":
        frame_name = request.form.get("frame_name", "").strip()
        price_text = request.form.get("price", "").strip()
        stock_text = request.form.get("stock", "").strip()
        image_file = request.files.get("image")

        if not frame_name:
            flash("Frame name is required.")
            return redirect("/admin-frames")

        try:
            price = float(price_text)
            stock = int(stock_text)
            if price < 0 or stock < 0:
                raise ValueError
        except (ValueError, TypeError):
            flash("Enter a valid price and stock.")
            return redirect("/admin-frames")

        try:
            image_name = save_frame_image(image_file)
        except ValueError as error:
            flash(str(error))
            return redirect("/admin-frames")

        conn = get_db()
        conn.execute("""
            INSERT INTO frames
            (frame_name, price, image, stock, status)
            VALUES (?, ?, ?, ?, 'Active')
        """, (frame_name, price, image_name, stock))
        conn.commit()
        conn.close()

        flash("New frame successfully added!")
        return redirect("/admin-frames")

    conn = get_db()
    frames = conn.execute(
        "SELECT * FROM frames ORDER BY id DESC"
    ).fetchall()
    conn.close()

    return render_template("admin/admin_frames.html", frames=frames)


@app.route("/admin-add-stock/<int:frame_id>", methods=["POST"])
def admin_add_stock(frame_id):
    if "admin_id" not in session:
        return redirect("/admin-login")

    try:
        new_stock = int(request.form.get("new_stock", ""))
        if new_stock <= 0:
            raise ValueError
    except (ValueError, TypeError):
        flash("New stock must be at least 1.")
        return redirect("/admin-frames")

    conn = get_db()
    result = conn.execute("""
        UPDATE frames
        SET stock=stock+?
        WHERE id=? AND status='Active'
    """, (new_stock, frame_id))
    conn.commit()
    conn.close()

    if result.rowcount == 0:
        flash("Frame not found or inactive.")
    else:
        flash("New stock added successfully!")

    return redirect("/admin-frames")


@app.route("/admin-update-frame/<int:frame_id>", methods=["POST"])
def admin_update_frame(frame_id):
    if "admin_id" not in session:
        return redirect("/admin-login")

    frame_name = request.form.get("frame_name", "").strip()
    price_text = request.form.get("price", "").strip()
    image_file = request.files.get("image")

    if not frame_name:
        flash("Frame name is required.")
        return redirect("/admin-frames")

    try:
        price = float(price_text)
        if price < 0:
            raise ValueError
    except (ValueError, TypeError):
        flash("Enter a valid price.")
        return redirect("/admin-frames")

    conn = get_db()
    frame = conn.execute(
        "SELECT * FROM frames WHERE id=?",
        (frame_id,)
    ).fetchone()

    if frame is None:
        conn.close()
        flash("Frame not found.")
        return redirect("/admin-frames")

    image_name = frame["image"]

    try:
        uploaded_image = save_frame_image(image_file)
        if uploaded_image:
            image_name = uploaded_image
    except ValueError as error:
        conn.close()
        flash(str(error))
        return redirect("/admin-frames")

    conn.execute("""
        UPDATE frames
        SET frame_name=?, price=?, image=?
        WHERE id=?
    """, (frame_name, price, image_name, frame_id))

    conn.commit()
    conn.close()

    flash("Frame details updated successfully!")
    return redirect("/admin-frames")


@app.route("/admin-deactivate-frame/<int:frame_id>", methods=["POST"])
def admin_deactivate_frame(frame_id):
    if "admin_id" not in session:
        return redirect("/admin-login")

    conn = get_db()
    conn.execute(
        "UPDATE frames SET status='Inactive' WHERE id=?",
        (frame_id,)
    )
    conn.commit()
    conn.close()

    flash("Frame deactivated.")
    return redirect("/admin-frames")


# ==========================================
# LOGOUT
# ==========================================

@app.route("/admin-logout")
def admin_logout():
    session.pop("admin_id", None)
    session.pop("admin_username", None)
    flash("Admin logged out successfully.")
    return redirect("/admin-login")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect("/")


# ==========================================
# START APPLICATION
# ==========================================

# Initialize the SQLite schema for both local runs and Gunicorn/Render imports.
create_table()

if __name__ == "__main__":
    app.run(debug=True)
