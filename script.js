// Don Wear - Asosiy mantiq va Telegram WebApp bog'lamasi

const tg = window.Telegram.WebApp;
tg.expand(); // Mini-App'ni to'liq ekranga ochish

// Mahsulotlar bazasi (Bularni keyinchalik o'zing o'zgartirasan)
const products = [
    { id: 1, title: "Old Money Shalvar (Bej)", price: 195000, category: "trousers", image: "https://images.unsplash.com/photo-1624378439575-d8705ad7ae80?w=500" },
    { id: 2, title: "Suede Bomber Jacket", price: 380000, category: "outerwear", image: "https://images.unsplash.com/photo-1551028719-00167b16eac5?w=500" },
    { id: 3, title: "Classik Qora Shalvar", price: 180000, category: "trousers", image: "https://images.unsplash.com/photo-1594633312681-425c7b97ccd1?w=500" },
    { id: 4, title: "Old Money Komplekt (Set)", price: 520000, category: "sets", image: "https://images.unsplash.com/photo-1489987707025-afc232f7ea0f?w=500" }
];

let cart = [];

// Tovarlarni ekranga chiqarish
const container = document.getElementById('products-container');

function renderProducts(category = 'all') {
    container.innerHTML = '';
    const filtered = category === 'all' ? products : products.filter(p => p.category === category);
    
    filtered.forEach(product => {
        const card = document.createElement('div');
        card.className = 'product-card';
        card.innerHTML = `
            <img src="${product.image}" alt="${product.title}" class="product-image">
            <div class="product-info">
                <div class="product-title">${product.title}</div>
                <div class="product-price">${product.price.toLocaleString()} so'm</div>
                <button class="add-to-cart-btn" onclick="addToCart(${product.id})">Tanlash</button>
            </div>
        `;
        container.appendChild(card);
    });
}

// Kategoriyalar bo'yicha filter
document.querySelectorAll('.cat-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
        document.querySelector('.cat-btn.active').classList.remove('active');
        e.target.classList.add('active');
        renderProducts(e.target.dataset.category);
    });
});

// Savatchaga qo'shish
function addToCart(id) {
    const product = products.find(p => p.id === id);
    const existing = cart.find(item => item.id === id);
    
    if (existing) {
        existing.quantity += 1;
    } else {
        cart.push({ ...product, quantity: 1 });
    }
    updateCartBar();
}

// Savatcha panelini yangilash
function updateCartBar() {
    const cartBar = document.getElementById('cart-bar');
    const countEl = document.getElementById('cart-count');
    const totalEl = document.getElementById('cart-total');

    const totalCount = cart.reduce((sum, item) => sum + item.quantity, 0);
    const totalPrice = cart.reduce((sum, item) => sum + (item.price * item.quantity), 0);

    if (totalCount > 0) {
        cartBar.classList.remove('hidden');
        countEl.textContent = `${totalCount} ta tovar`;
        totalEl.textContent = `${totalPrice.toLocaleString()} so'm`;
    } else {
        cartBar.classList.add('hidden');
    }
}

// Aqlli Razmer Kalkulyatori mantiqi
const modal = document.getElementById('size-modal');
const sizeBtn = document.getElementById('size-guide-btn');
const closeBtn = document.querySelector('.close-modal');

sizeBtn.onclick = () => modal.classList.remove('hidden');
closeBtn.onclick = () => modal.classList.add('hidden');
window.onclick = (e) => { if (e.target === modal) modal.classList.add('hidden'); }

document.getElementById('calculate-size').onclick = () => {
    const height = document.getElementById('user-height').value;
    const weight = document.getElementById('user-weight').value;
    const resultBox = document.getElementById('size-result');

    if (!height || !weight) {
        resultBox.textContent = "Iltimos, bo'y va vazningizni kiriting!";
        return;
    }

    let size = "M";
    if (weight > 75 || height > 180) size = "XL";
    else if (weight > 68 || height > 175) size = "L";
    else if (weight < 53) size = "S";

    resultBox.textContent = `Sizga tavsiya qilinadigan razmer: ${size} 🎯`;
};

// Buyurtmani botga yuborish (Checkout)
document.getElementById('checkout-btn').onclick = () => {
    if (cart.length === 0) return;

    const orderData = {
        items: cart,
        total: cart.reduce((sum, item) => sum + (item.price * item.quantity), 0)
    };

    // Botga ma'lumotni yuborish
    tg.sendData(JSON.stringify(orderData));
    tg.close();
};

// Dastlabki ishga tushish
renderProducts();