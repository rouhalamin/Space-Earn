# Space Earn – Setup Guide

## ساختار فایل‌ها

```
space_earn/
├── space_earn_bot.py          # بک‌اند پایتون (Bot + API Server)
├── index.html                 # مینی‌اپ فرانت‌اند
├── tonconnect-manifest.json   # اطلاعات TonConnect
├── requirements.txt
│
├── moon.png        ← تصویر سیاره Moon
├── mars.png        ← تصویر Mars
├── jupiter.png     ← تصویر Jupiter
├── saturn.png      ← تصویر Saturn
├── uranus.png      ← تصویر Uranus
├── neptune.png     ← تصویر Neptune
├── pluto.png       ← تصویر Pluto
├── sun.png         ← تصویر Sun
├── milkyway.png    ← تصویر Milky Way
├── blackhole.png   ← تصویر Black Hole
└── ton618.png      ← تصویر TON 618
```

## ۱. متغیرهای محیطی

```bash
export BOT_TOKEN="توکن_بات_تلگرام_خود"
export MINI_APP_URL="https://your-domain.com"
export CLICK_SECRET="یک_رشته_تصادفی_قوی"
```

## ۲. نصب وابستگی‌ها

```bash
pip install -r requirements.txt
```

## ۳. اجرا

```bash
python space_earn_bot.py
```

سرور API روی پورت `8080` و بات تلگرام با polling فعال می‌شود.

## ۴. Deploy (Production)

### با nginx:
```nginx
server {
    listen 443 ssl;
    server_name your-domain.com;

    # Mini App (static files)
    location / {
        root /var/www/space_earn;
        index index.html;
    }

    # API Proxy
    location /api/ {
        proxy_pass http://127.0.0.1:8080/api/;
        proxy_set_header Host $host;
    }
}
```

### با systemd:
```ini
[Unit]
Description=Space Earn Bot
After=network.target

[Service]
WorkingDirectory=/opt/space_earn
ExecStart=/usr/bin/python3 space_earn_bot.py
EnvironmentFile=/opt/space_earn/.env
Restart=always

[Install]
WantedBy=multi-user.target
```

## ۵. تنظیم مینی‌اپ در BotFather

```
/newapp → انتخاب بات
URL: https://your-domain.com
```

## ۶. فایل‌های تصویر سیارات

باید تصاویر را خودتان تهیه کنید (فرمت PNG، ترجیحاً ۲۵۶×۲۵۶):
- می‌توانید از NASA Image Gallery: https://images.nasa.gov استفاده کنید
- یا از Freepik / Flaticon برای آیکون‌های رایگان
- نام فایل‌ها باید دقیقاً مطابق لیست بالا باشد

## ۷. TonConnect Manifest

فایل `tonconnect-manifest.json` را در ریشه دامنه قرار دهید و `url` و `iconUrl` را ویرایش کنید.

## سیستم امنیتی کلیک

هر batch کلیک قبل از ارسال با HMAC-SHA256 امضا می‌شود:
- کلاینت secret را از `/api/sign_secret` می‌گیرد
- امضا روی `{user_id}:{clicks}:{timestamp}` محاسبه می‌شود
- سرور timestamp را با پنجره ۳۰ ثانیه validate می‌کند
- هر امضای تکراری reject می‌شود

## سیستم Referral

- هر کاربر لینک اختصاصی دارد: `t.me/BOT?start=ref_USER_ID`
- به محض join کردن کاربر جدید، ۱۰,۰۰۰ امتیاز به referrer اضافه می‌شود
- هر کاربر فقط یک بار می‌تواند referral bonus بدهد
