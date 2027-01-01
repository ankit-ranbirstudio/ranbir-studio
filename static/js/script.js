
const frames = [
    {
        name: "Premium Golden Frame",
        price: 250,
        image: "https://placehold.co/400x300/222222/D6B45C?text=Golden+Frame"
    },
    {
        name: "Classic Black Frame",
        price: 300,
        image: "https://placehold.co/400x300/222222/D6B45C?text=Black+Frame"
    },
    {
        name: "Royal Wooden Frame",
        price: 350,
        image: "https://placehold.co/400x300/222222/D6B45C?text=Wooden+Frame"
    }
];

const gallery = document.getElementById("frameGallery");

if (gallery) {
    frames.forEach((frame, index) => {
        gallery.innerHTML += `
            <div class="frame-card">
                <img src="${frame.image}" alt="${frame.name}">
                <h3>${frame.name}</h3>
                <p>₹${frame.price} / Piece</p>

                <label>Quantity (15 to 90)</label>

                <div class="quantity-box">
                    <button onclick="changeQty(${index}, -1)">−</button>

                    <input
                        type="number"
                        id="qty-${index}"
                        min="15"
                        max="90"
                        value="15"
                        oninput="calculateTotal(${index})"
                    >

                    <button onclick="changeQty(${index}, 1)">+</button>
                </div>

                <h3 id="total-${index}">
                    Total: ₹${frame.price * 15}
                </h3>

                <button onclick="orderFrame(${index})">
                    Order Now
                </button>
            </div>
        `;
    });
}

function changeQty(index, change) {
    const input = document.getElementById(`qty-${index}`);
    let qty = Number(input.value) || 15;

    qty = Math.max(15, Math.min(90, qty + change));

    input.value = qty;
    calculateTotal(index);
}

function calculateTotal(index) {
    const qty = Number(document.getElementById(`qty-${index}`).value);
    const total = document.getElementById(`total-${index}`);

    if (qty < 15 || qty > 90 || !Number.isInteger(qty)) {
        total.textContent = "Quantity 15 से 90 के बीच रखें";
        return;
    }

    total.textContent = "Total: ₹" + (qty * frames[index].price);
}

function orderFrame(index) {
    const qty = Number(document.getElementById(`qty-${index}`).value);

    if (!Number.isInteger(qty) || qty < 15 || qty > 90) {
        alert("कृपया 15 से 90 के बीच Quantity चुनें।");
        return;
    }

    alert(
        frames[index].name +
        "\nQuantity: " + qty +
        "\nTotal: ₹" + (qty * frames[index].price)
    );
}
