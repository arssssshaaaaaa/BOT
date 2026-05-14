import logging
import sqlite3
import re
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, CallbackContext
import httpx
import datetime
import csv
from io import BytesIO, StringIO

TOKEN = '1398566488:ZVqgsxaRiM3rOfoW2TTeOwOJblwg48qex1M'

SALES_TEAM_IDS = [333484766 , 1389731003]
ALLOWED_EXPORT_IDS = [333484766 , 1389731003]

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

DB_NAME = 'bot_data.db'

LOAN_TABLE = {
    50000000: {"12": 4703000, "24": 2618000},
    100000000: {"12": 9407000, "24": 5237000},
    200000000: {"12": 18815000, "24": 10470000},
    300000000: {"12": 28200000, "24": 15700000},
    500000000: {"12": 47038000, "24": 26186000},
}

def init_db():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            chat_id INTEGER PRIMARY KEY,
            step TEXT,
            first_name TEXT,
            last_name TEXT,
            amount TEXT,
            duration TEXT,
            phone TEXT,
            cheque_status TEXT
        )
    ''')
    conn.commit()
    conn.close()
    print("✅ Database initialized")

def update_user(chat_id, step=None, first_name=None, last_name=None, amount=None, duration=None, phone=None, cheque_status=None):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users (chat_id, step) VALUES (?, ?)", (chat_id, step or 'START'))
    if step: c.execute("UPDATE users SET step=? WHERE chat_id=?", (step, chat_id))
    if first_name: c.execute("UPDATE users SET first_name=? WHERE chat_id=?", (first_name, chat_id))
    if last_name: c.execute("UPDATE users SET last_name=? WHERE chat_id=?", (last_name, chat_id))
    if amount: c.execute("UPDATE users SET amount=? WHERE chat_id=?", (amount, chat_id))
    if duration: c.execute("UPDATE users SET duration=? WHERE chat_id=?", (duration, chat_id))
    if phone: c.execute("UPDATE users SET phone=? WHERE chat_id=?", (phone, chat_id))
    if cheque_status: c.execute("UPDATE users SET cheque_status=? WHERE chat_id=?", (cheque_status, chat_id))
    conn.commit()
    conn.close()

def get_user_data(chat_id):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT step, first_name, last_name, amount, duration, phone, cheque_status FROM users WHERE chat_id=?", (chat_id,))
    data = c.fetchone()
    conn.close()
    return data

def format_number(num):
    return f"{num:,}".replace(",", "٫")

def get_monthly_payment(amount, duration):
    if amount in LOAN_TABLE:
        return LOAN_TABLE[amount][duration]
    return None

def export_users_to_csv():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT chat_id, first_name, last_name, amount, duration, phone, cheque_status FROM users WHERE phone IS NOT NULL AND phone != ''")
    users = c.fetchall()
    conn.close()
    
    if not users:
        return None
    
    output = BytesIO()
    string_io = StringIO()
    string_io.write('\ufeff')
    
    writer = csv.writer(string_io)
    writer.writerow(["Chat ID", "نام", "نام خانوادگی", "مبلغ (تومان)", "مدت (ماه)", "شماره تماس", "وضعیت چک"])
    
    for user in users:
        chat_id, first_name, last_name, amount, duration, phone, cheque_status = user
        
        amount_str = ""
        if amount and amount != "":
            try:
                amt_int = int(amount)
                amount_str = f"{amt_int:,}".replace(",", "٫") + " تومان"
            except:
                amount_str = str(amount)
        
        duration_str = ""
        if duration and duration != "":
            duration_str = str(duration) + " ماه"
        
        # درست کردن شماره تماس با فرمول اکسل
        phone_str = ""
        if phone and phone != "":
            # راه حل 1: اضافه کردن ' در اول شماره
            phone_str = "'" + str(phone)
            # راه حل 2: یا استفاده از فرمول ="" 
            # phone_str = '="' + str(phone) + '"'
        
        row = [
            str(chat_id) if chat_id else "",
            first_name if first_name else "",
            last_name if last_name else "",
            amount_str,
            duration_str,
            phone_str,
            cheque_status if cheque_status else ""
        ]
        writer.writerow(row)
    
    output.write(string_io.getvalue().encode('utf-8'))
    output.seek(0)
    return output

FAQ_RESPONSES = {
    "ضمانت": "✅ تسهیلات آریان کارت *بدون نیاز به ضامن* است.\nفقط با ارائه چک صیادی و سفته متقاضی قابل ثبت است.",
    "چک برگشتی": "⚠️ شرط اعتبارسنجی: *فاقد چک برگشتی* در سیستم بانکی.",
    "مدت زمان": "⏱️ نهایت *۳۰ روز کاری* از زمان ثبت درخواست، تسهیلات شما پرداخت می‌شود.",
    "مبلغ": "💰 مبالغ قابل تسهیلات:\n• ۵۰ میلیون تومان\n• ۱۰۰ میلیون تومان\n• ۲۰۰ میلیون تومان\n• ۳۰۰ میلیون تومان\n• ۵۰۰ میلیون تومان",
    "مدت بازپرداخت": "📅 مدت بازپرداخت تا *۲۴ ماه* (۱۲ و ۲۴ ماهه)",
    "سود": "📈 نرخ سود تسهیلات: ۲۳٪ (بانکی)",
    "مدارک": "📄 مدارک مورد نیاز:\n• کارت ملی\n• شناسنامه\n• چک صیادی\n• سفته",
}

async def start(update: Update, context: CallbackContext):
    chat_id = update.effective_chat.id
    update_user(chat_id, step='WAITING_FIRST_NAME')
    await update.message.reply_text(
        "🏦 *به سامانه تسهیلاتی کارت آریان (بانک ایران زمین) خوش آمدید*\n\n"
        "✨ *آریان کارت ؛ تجربه‌ای متفاوت از بانکداری مدرن*\n"
        "🤝 *همراهی مطمئن در مسیر رشد شما*\n\n"
        "📊 *آمار:* ۱۳۴K کاربر ماهانه\n\n"
        "🔰 لطفاً *نام* خود را وارد کنید:",
        parse_mode='Markdown'
    )

async def export_command(update: Update, context: CallbackContext):
    chat_id = update.effective_chat.id
    
    if chat_id not in ALLOWED_EXPORT_IDS:
        await update.message.reply_text("❌ شما دسترسی به این کامند ندارید.")
        return
    
    await update.message.reply_text("📊 در حال آماده‌سازی فایل... لطفاً صبر کنید.")
    
    try:
        csv_file = export_users_to_csv()
        
        if csv_file is None:
            await update.message.reply_text("❌ هیچ کاربر کاملی در دیتابیس وجود ندارد.\n\n⚠️ توجه: فقط کاربرانی که شماره تماس وارد کرده‌اند نمایش داده می‌شوند.")
            return
        
        await context.bot.send_document(
            chat_id=chat_id,
            document=csv_file,
            filename="users_export.csv",
            caption=f"📋 *لیست کاربران ثبت‌نامی*\n\nتاریخ: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"
        )
        
    except Exception as e:
        logger.error(f"Export error: {e}")
        await update.message.reply_text(f"❌ خطا: {str(e)}")

async def button_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    data = query.data
    
    user_info = get_user_data(chat_id)
    if not user_info:
        await query.edit_message_text("❌ خطا. لطفاً /start بزنید.")
        return
    
    step, fn, ln, amount, duration, phone, cheque_status = user_info
    
    if data.startswith('amount_'):
        amount_map = {
            'amount_50': '50000000',
            'amount_100': '100000000',
            'amount_200': '200000000',
            'amount_300': '300000000',
            'amount_500': '500000000'
        }
        amount_text = {
            'amount_50': '۵۰ میلیون تومان',
            'amount_100': '۱۰۰ میلیون تومان',
            'amount_200': '۲۰۰ میلیون تومان',
            'amount_300': '۳۰۰ میلیون تومان',
            'amount_500': '۵۰۰ میلیون تومان'
        }
        update_user(chat_id, step='WAITING_DURATION', amount=amount_map[data])
        
        keyboard = [
            [InlineKeyboardButton("📅 ۱۲ ماهه", callback_data='dur_12')],
            [InlineKeyboardButton("📅 ۲۴ ماهه", callback_data='dur_24')]
        ]
        
        amt = int(amount_map[data])
        monthly_12 = format_number(LOAN_TABLE[amt]["12"])
        monthly_24 = format_number(LOAN_TABLE[amt]["24"])
        
        await query.edit_message_text(
            f"💰 مبلغ وام: {amount_text[data]}\n\n"
            f"📊 اقساط ماهیانه:\n"
            f"• ۱۲ ماهه: {monthly_12} تومان\n"
            f"• ۲۴ ماهه: {monthly_24} تومان\n\n"
            f"📅 مدت بازپرداخت را انتخاب کنید:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    
    elif data.startswith('dur_'):
        duration_text = '12' if data == 'dur_12' else '24'
        duration_show = '۱۲ ماه' if data == 'dur_12' else '۲۴ ماه'
        update_user(chat_id, step='WAITING_CHEQUE', duration=duration_text)
        
        keyboard = [
            [InlineKeyboardButton("✅خیر ، هیچ چک برگشتی ندارم", callback_data='cheque_ok')],
            [InlineKeyboardButton("❌ بله متأسفانه دارم", callback_data='cheque_not')]
        ]
        
        await query.edit_message_text(
            f"💰 مبلغ وام: {format_number(int(amount))} تومان\n"
            f"📅 مدت بازپرداخت: {duration_show}\n"
            f"💵 قسط ماهیانه: {format_number(get_monthly_payment(int(amount), duration_text))} تومان\n\n"
            f"📋 *شرط اعتبارسنجی:*\n"
            f"فاقد چک برگشتی در سیستم بانکی\n\n"
            f"آیا چک برگشتی دارید؟",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode='Markdown'
        )
    
    elif data == 'cheque_ok':
        update_user(chat_id, step='WAITING_PHONE', cheque_status='بدون چک برگشتی')
        await query.edit_message_text(
            f"✅ تأیید شد!\n\n"
            f"📋 *ضمانت:* بدون نیاز به ضامن\n"
            f"📄 *مدارک:* چک صیادی + سفته متقاضی\n"
            f"⏱️ *مدت پرداخت:* فوری !\n\n"
            f"📞 لطفاً *شماره تماس* خود را وارد کنید:",
            parse_mode='Markdown'
        )
    
    elif data == 'cheque_not':
        await query.edit_message_text(
            "❌ *متأسفانه با توجه به وجود چک برگشتی*\n\n"
            "شما واجد شرایط دریافت تسهیلات نیستید.\n\n"
            "پس از رفع مشکل چک برگشتی، می‌توانید مجدداً اقدام کنید.\n\n"
            "🙏 از اعتماد شما سپاسگزاریم.",
            parse_mode='Markdown'
        )
        update_user(chat_id, step='REJECTED')

async def handle_message(update: Update, context: CallbackContext):
    chat_id = update.effective_chat.id
    text = update.message.text.strip()
    
    for keyword, response in FAQ_RESPONSES.items():
        if keyword in text:
            await update.message.reply_text(response, parse_mode='Markdown')
            return
    
    if re.search(r'(چند روز|چه مدت|زمان|مدت|چند ماه)', text):
        await update.message.reply_text(
            "⏱️ *زمان پرداخت تسهیلات:*\n"
            " \n\n"
            "📅 *مدت بازپرداخت:* تا ۲۴ ماه (۱۲ و ۲۴ ماهه)",
            parse_mode='Markdown'
        )
        return
    
    if re.search(r'(مبلغ|چقدر|تسهیلات|وام)', text):
        await update.message.reply_text(
            "💰 *مبالغ قابل تسهیلات:*\n"
            "• ۵۰ میلیون تومان\n"
            "• ۱۰۰ میلیون تومان\n"
            "• ۲۰۰ میلیون تومان\n"
            "• ۳۰۰ میلیون تومان\n"
            "• ۵۰۰ میلیون تومان\n\n"
            "برای ثبت درخواست /start را بزنید.",
            parse_mode='Markdown'
        )
        return
    
    user_info = get_user_data(chat_id)
    if not user_info:
        await update.message.reply_text("❌ خطا. لطفاً /start بزنید.")
        return
    
    step, fn, ln, amount, duration, phone, cheque_status = user_info
    
    if step == 'WAITING_FIRST_NAME':
        if len(text) < 2:
            await update.message.reply_text("❌ نام باید حداقل ۲ حرف باشد:")
            return
        update_user(chat_id, step='WAITING_LAST_NAME', first_name=text)
        await update.message.reply_text(f"✅ نام شما: {text}\n\nلطفاً *نام خانوادگی* را وارد کنید:", parse_mode='Markdown')
        return
    
    if step == 'WAITING_LAST_NAME':
        if len(text) < 2:
            await update.message.reply_text("❌ نام خانوادگی باید حداقل ۲ حرف باشد:")
            return
        update_user(chat_id, step='WAITING_AMOUNT', last_name=text)
        
        keyboard = [
            [InlineKeyboardButton("💰 ۵۰ میلیون", callback_data='amount_50')],
            [InlineKeyboardButton("💰 ۱۰۰ میلیون", callback_data='amount_100')],
            [InlineKeyboardButton("💰 ۲۰۰ میلیون", callback_data='amount_200')],
            [InlineKeyboardButton("💰 ۳۰۰ میلیون", callback_data='amount_300')],
            [InlineKeyboardButton("💰 ۵۰۰ میلیون", callback_data='amount_500')]
        ]
        
        await update.message.reply_text(
            f"✅ نام کامل: {fn} {text}\n\n"
            f"🏦 *آریان کارت*\n\n"
            f"💰 *مبلغ تسهیلات* را انتخاب کنید:",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode='Markdown'
        )
        return
    
    if step == 'WAITING_PHONE':
        if text.isdigit() and len(text) == 11 and text.startswith("09"):
            update_user(chat_id, step='COMPLETED', phone=text)
            
            amt = int(amount)
            monthly = get_monthly_payment(amt, duration)
            
            report = f"""🆕 درخواست جدید آریان کارت

👤 نام: {fn} {ln}
💰 مبلغ: {format_number(amt)} تومان
📅 مدت: {duration} ماه
💵 قسط: {format_number(monthly)} تومان
📋 وضعیت چک: {cheque_status}
📞 تلفن: {text}

🏦 آریان کارت - تجربه‌ای متفاوت از بانکداری مدرن"""
            
            for team_id in SALES_TEAM_IDS:
                try:
                    await context.bot.send_message(chat_id=team_id, text=report)
                    logger.info(f"Report sent to {team_id}")
                except Exception as e:
                    logger.error(f"Error sending to {team_id}: {e}")
            
            site_link = "https://bankearian.com/user-register/5022294035981481"
            keyboard = [[InlineKeyboardButton("🌐 لینک ثبت نام و دریافت آریان کارت", url=site_link)]]
            
            await update.message.reply_text(
                f"✅ *درخواست شما با موفقیت ثبت شد!*\n\n"
                f"📊 خلاصه درخواست:\n"
                f"💰 مبلغ: {format_number(amt)} تومان\n"
                f"📅 مدت: {duration} ماه\n"
                f"💵 قسط ماهیانه: {format_number(monthly)} تومان\n"
                f"📋 وضعیت چک: {cheque_status}\n\n"
                f"⏱️ جهت ادامه فرآیند و صدور کارت لطفاً از طریق لینک زیر ثبت نام کنید .\n\n"
                f"🔗 ",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode='Markdown'
            )
            return
        else:
            await update.message.reply_text("❌ شماره معتبر نیست.\nلطفاً شماره ۱۱ رقمی (مثال: 09123456789) وارد کنید:")
            return
    
    await update.message.reply_text("❌ خطا. لطفاً /start بزنید.")

async def post_init(application: Application):
    init_db()

def main():
    print("🤖 آریان کارت - ربات هوشمند بانکداری مدرن")
    print("🏦 https://www.bankearian.com")
    application = Application.builder().token(TOKEN).base_url('https://tapi.bale.ai/bot').post_init(post_init).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("export", export_command))
    application.add_handler(CallbackQueryHandler(button_callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("✅ ربات با موفقیت اجرا شد!")
    application.run_polling()

if __name__ == '__main__':
    main()
