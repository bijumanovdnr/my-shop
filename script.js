// MAHSULOTLAR BAZASI (DON WEAR - Old Money & Rich Casual)
const products = [
    {
        id: 1,
        title: "Old Money Shalvar (Bej)",
        price: 195000,
        category: "pastki",
        image: "https://images.unsplash.com/photo-1594938298603-c8148c4dae35?w=500"
    },
    {
        id: 2,
        title: "Suede Bomber Jacket",
        price: 380000,
        category: "ustki",
        image: "https://images.unsplash.com/photo-1551028719-00167b16eac5?w=500"
    },
    {
        id: 3,
        title: "Qalin taglikli Lofer (Qora)",
        price: 259000,
        category: "oyoq",
        image: "https://images.unsplash.com/photo-1533867617858-e7b97e0605df?w=500"
    },
    {
        id: 4,
        title: "Zamsha Krossovka (To'q ko'k)",
        price: 399000,
        category: "oyoq",
        image: "https://images.unsplash.com/photo-1525966222134-fcfa99b8ae77?w=500"
    },
    {
        id: 5,
        title: "Klassik Qora Palto",
        price: 649000,
        category: "ustki",
        image: "https://images.unsplash.com/photo-1539571696357-5a69c17a67c6?w=500"
    },
    {
        id: 6,
        title: "Old Money Look (To'plam)",
        price: 750000,
        category: "look",
        image: "https://images.unsplash.com/photo-1617137984095-74e4e5e3613f?w=500"
    }
];

let cart = [];
let favorites = [];

// Sahifa yuklanganda mahsulotlarni chiqarish
document.addEventListener("DOMContentLoaded", () => {
    displayProducts(products);
});

// Mahsulotlarni ekranga chiqarish
function displayProducts(items) {
    const container = document.getElementById("products-list");
    container.innerHTML = "";

    if (items.length === 0) {
        container.innerHTML = "<p style='grid-column: span 2; text-align: center; color: #94a3b8; padding: 20px;'>Mahsulot topilmadi</p>";
        return;
    }

    items.forEach(product => {
        const isFav = favorites.some(fav => fav.id === product.id);
        const card = document.createElement("div");
        card.className = "product-card";
        card.innerHTML = `
            <div class="product-img-box">
                <img src="${product.image}" alt="${product.title}">
                <button class="fav-btn" onclick="toggleFavorite(${product.id})">${isFav ? '❤️' : '🤍'}</button>
            </div>
            <div class="product-info">
                <h4 class="product-title">${product.title}</h4>
                <div class="product-price">${product.price.toLocaleString()} so'm</div>
                <button class="add-cart-btn" onclick="addToCart(${product.id})">Savatga qo'shish</button>
            </div>
        `;
        container.appendChild(card);
    });
}

// Kategoriyalar bo'yicha filtrlash
function filterCategory(category, element) {
    document.querySelectorAll(".cat-item").forEach(item => item.classList.remove("active"));
    element.classList.add("active");

    if (category === 'all') {
        displayProducts(products);
    } else {
        const filtered = products.filter(p => p.category === category);
        displayProducts(filtered);
    }
}

// Qidiruv funksiyasi
function searchProducts() {
    const query = document.getElementById("search-input").value.toLowerCase();
    const filtered = products.filter(p => p.title.toLowerCase().includes(query));
    displayProducts(filtered);
}

// Savatga qo'shish
function addToCart(productId) {
    const product = products.find(p => p.id === productId);
    const cartItem = cart.find(item => item.id === productId);

    if (cartItem) {
        cartItem.quantity += 1;
    } else {
        cart.push({ ...product, quantity: 1 });
    }

    updateCartUI();
    showNotification("Mahsulot savatga qo'shildi! 🛍");
}

// Savatni yangilash
function updateCartUI() {
    const countEl = document.getElementById("cart-count");
    const container = document.getElementById("cart-items-container");
    const totalEl = document.getElementById("cart-total-price");

    const totalCount = cart.reduce((sum, item) => sum + item.quantity, 0);
    countEl.innerText = totalCount;

    if (cart.length === 0) {
        container.innerHTML = "<p style='text-align: center; color: #94a3b8; padding: 20px;'>Savatingiz bo'sh</p>";
        totalEl.innerText = "0 so'm";
        return;
    }

    container.innerHTML = "";
    let totalPrice = 0;

    cart.forEach(item => {
        totalPrice += item.price * item.quantity;
        const div = document.createElement("div");
        div.style.cssText = "display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; background: rgba(255,255,255,0.03); padding: 10px; border-radius: 10px;";
        div.innerHTML = `
            <div>
                <h5 style="font-size: 13px; margin-bottom: 4px;">${item.title}</h5>
                <small style="color: #94a3b8;">${item.price.toLocaleString()} so'm x ${item.quantity}</small>
            </div>
            <button onclick="removeFromCart(${item.id})" style="background: none; border: none; color: #ff5252; cursor: pointer; font-size: 16px;">🗑</button>
        `;
        container.appendChild(div);
    });

    totalEl.innerText = `${totalPrice.toLocaleString()} so'm`;
}

// Savatdan o'chirish
function removeFromCart(productId) {
    cart = cart.filter(item => item.id !== productId);
    updateCartUI();
}

// Sevimlilarga qo'shish
function toggleFavorite(productId) {
    const product = products.find(p => p.id === productId);
    const index = favorites.findIndex(fav => fav.id === productId);

    if (index > -1) {
        favorites.splice(index, 1);
    } else {
        favorites.push(product);
    }

    document.getElementById("fav-count").innerText = favorites.length;
    displayProducts(products);
    updateFavoritesUI();
}

function updateFavoritesUI() {
    const container = document.getElementById("fav-items-container");
    if (favorites.length === 0) {
        container.innerHTML = "<p style='text-align: center; color: #94a3b8; padding: 20px;'>Sevimlilar bo'sh</p>";
        return;
    }
    container.innerHTML = "";
    favorites.forEach(item => {
        const div = document.createElement("div");
        div.style.cssText = "display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; background: rgba(255,255,255,0.03); padding: 10px; border-radius: 10px;";
        div.innerHTML = `
            <span style="font-size: 13px;">${item.title}</span>
            <strong style="color: #c5a880; font-size: 13px;">${item.price.toLocaleString()} so'm</strong>
        `;
        container.appendChild(div);
    });
}

// Aqlli razmer hisoblagich
function calculateSize() {
    const height = document.getElementById("user-height").value;
    const weight = document.getElementById("user-weight").value;
    const resultBox = document.getElementById("size-result");

    if (!height || !weight) {
        resultBox.style.display = "block";
        resultBox.innerText = "Iltimos, bo'y va vazningizni kiriting!";
        return;
    }

    let size = "M";
    let pantSize = "32";

    if (weight < 55) { size = "S"; pantSize = "29-30"; }
    else if (weight >= 55 && weight <= 68) { size = "M"; pantSize = "31-32"; }
    else if (weight > 68 && weight <= 78) { size = "L"; pantSize = "33-34"; }
    else { size = "XL"; pantSize = "36+"; }

    resultBox.style.display = "block";
    resultBox.innerHTML = `Siz uchun tavsiya etilgan o'lcham:<br><b>Kiyim: ${size} | Shim: ${pantSize}</b>`;
}

// Buyurtmani rasmiylashtirish va botga yuborish
function checkoutOrder() {
    if (cart.length === 0) {
        alert("Savatingiz bo'sh!");
        return;
    }

    const total = cart.reduce((sum, item) => sum + (item.price * item.quantity), 0);
    const orderData = {
        items: cart,
        total: total
    };

    if (window.Telegram && window.Telegram.WebApp) {
        window.Telegram.WebApp.sendData(JSON.stringify(orderData));
        window.Telegram.WebApp.close();
    } else {
        alert("Buyurtma qabul qilindi! (Telegram WebApp muhitida ishlaydi)");
    }
}

// Modal oynalarni boshqarish
function openModal(modalId) {
    document.getElementById(modalId).style.display = "flex";
    if (modalId === 'favorites-modal') updateFavoritesUI();
}

function closeModal(modalId) {
    document.getElementById(modalId).style.display = "none";
}

function scrollToProducts() {
    document.getElementById("products-area").scrollIntoView({ behavior: 'smooth' });
}

function scrollToTop() {
    window.scrollTo({ top: 0, behavior: 'smooth' });
}

// Rasmiy kanalga o'tish funksiyasi
function openTelegramChannel() {
    window.open("https://t.me/DON_WEAR_17", "_blank");
}

function showNotification(text) {
    // Oddiy xabar chiqazish
    console.log(text);
}