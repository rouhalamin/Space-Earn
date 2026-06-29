# Space Earn – Deployment Guide (Webhook / Serverless)

## ساختار فایل‌های مورد نیاز

```
your-repo/
├── space_earn_bot.py      ← فایل اصلی پایتون (بک‌اند)
├── requirements.txt       ← وابستگی‌ها
├── render.yaml            ← تنظیمات Render (اختیاری)
├── Procfile               ← برای Railway (اختیاری)
└── README.md
```

فایل‌های HTML مینی‌اپ را در یک ریپو جداگانه یا شاخه `gh-pages` بگذار.

---

## ۱. تنظیمات اولیه

در ابتدای `space_earn_bot.py` این سه مقدار را وارد کن:

```python
BOT_TOKEN    = "7123456789:AAFxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
WEBHOOK_URL  = "https://space-earn.onrender.com"     # آدرس سرویس تو
MINI_APP_URL = "https://username.github.io/space-earn"  # آدرس مینی‌اپ
```

> **نکته امنیتی**: در محیط production این مقادیر را از طریق متغیر محیطی (Environment Variable) در داشبورد هاست ست کن تا توکن توکار کد نشود.

---

## ۲. دیپلوی روی Render.com (رایگان)

1. ریپو گیت‌هاب خود را به [render.com](https://render.com) متصل کن
2. گزینه **New Web Service** را انتخاب کن
3. مقادیر زیر را تنظیم کن:
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn space_earn_bot:app --host 0.0.0.0 --port $PORT`
4. در بخش **Environment Variables** اضافه کن:
   ```
   BOT_TOKEN    = توکن_بات_تلگرامت
   WEBHOOK_URL  = https://نام-سرویست.onrender.com
   MINI_APP_URL = https://آدرس-مینی‌اپت
   CLICK_SECRET = یک_رشته_تصادفی_قوی
   ```
5. پس از deploy، آدرس نهایی را به عنوان `WEBHOOK_URL` ست کن و دوباره deploy کن

---

## ۳. دیپلوی روی Railway.app (رایگان)

1. ریپو گیت‌هاب خود را به [railway.app](https://railway.app) وارد کن
2. پروژه جدید بساز → **Deploy from GitHub**
3. Environment Variables را مطابق بالا ست کن
4. Railway به صورت خودکار `Procfile` را می‌خواند و اجرا می‌کند

---

## ۴. دیپلوی مینی‌اپ روی GitHub Pages (رایگان)

1. یک ریپو جدید بساز (مثل `space-earn-miniapp`)
2. فایل `index.html` و تصاویر سیارات را در ریشه ریپو قرار بده
3. در Settings → Pages گزینه **Deploy from branch: main** را فعال کن
4. آدرس نهایی: `https://username.github.io/space-earn-miniapp`
5. این آدرس را در `MINI_APP_URL` بات پایتون قرار بده

---

## ۵. تنظیم مینی‌اپ در BotFather

```
/mybots → انتخاب بات → Bot Settings → Menu Button → Set URL
→ آدرس GitHub Pages مینی‌اپ را وارد کن
```

---

## ۶. تست نهایی

```bash
# تست سلامت سرور
curl https://space-earn.onrender.com/health

# پاسخ صحیح:
# {"status": "ok", "service": "space_earn"}
```

---

## معماری سیستم

```
کاربر تلگرام
     │
     ├─ /start  ──────────────────────────────► بک‌اند (Render)
     │                                               │
     │   ◄──── دکمه "Launch Space Earn" ────────────┘
     │                  │
     └─ کلیک روی دکمه ─► مینی‌اپ (GitHub Pages)
                              │
                    ┌─────────┴──────────┐
                    │  POST /api/sync    │
                    │  POST /api/clicks  │  ──► بک‌اند (Render)
                    │  POST /api/wallet  │           │
                    └────────────────────┘     SQLite DB
```

---

## نکات مهم

- **Render رایگان**: سرویس بعد از ۱۵ دقیقه بی‌فعالیت به حالت sleep می‌رود. برای جلوگیری از این مسئله می‌توانی از UptimeRobot هر ۱۴ دقیقه یک‌بار به `/health` ping بزند
- **SQLite**: برای پروژه اولیه کافی است. در صورت رشد کاربران به PostgreSQL مهاجرت کن (Render PostgreSQL رایگان دارد)
- **HMAC Secret**: حتماً یک رشته تصادفی طولانی انتخاب کن و آن را در متغیر محیطی نگه دار
