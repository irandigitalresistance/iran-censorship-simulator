"""Shared Persian and English wording for both volunteer interfaces."""

import locale


STRINGS = {
    "title": ("Filtering Lab Diagnostics", "عیب‌یابی اتصال"),
    "intro": (
        "You can create a connectivity report for the Filtering Lab. Online checks make ordinary HTTPS requests to the listed services.",
        "می‌توانید برای آزمایشگاه فیلترینگ گزارش وضعیت اتصال بسازید. بررسی برخط فقط درخواست‌های عادی HTTPS به سرویس‌های فهرست‌شده می‌فرستد.",
    ),
    "privacy": (
        "Your network operator and the test services may see traffic from online checks. The report contains results from this session, elapsed times and an approximate date. It excludes addresses, packet captures and browsing history.",
        "اپراتور شبکه و سرویس‌های آزمایشی ممکن است ترافیک بررسی برخط را ببینند. گزارش شامل نتیجه‌های همین نوبت، زمان‌های نسبی و تاریخ تقریبی است. نشانی‌های شبکه، بسته‌های ضبط‌شده و تاریخچهٔ مرور در آن ذخیره نمی‌شوند.",
    ),
    "sharing": (
        "You decide whether to save or email the ZIP. Email can identify you. After import, the lab owner keeps detailed results privately for up to 30 days. That limit covers lab records only.",
        "تصمیم برای ذخیره یا ایمیل کردن فایل ZIP با شماست. ایمیل می‌تواند هویت فرستنده را آشکار کند. مسئول آزمایشگاه، جزئیات واردشده را حداکثر ۳۰ روز به‌صورت خصوصی نگه می‌دارد. این مدت فقط برای پرونده‌های داخل آزمایشگاه است.",
    ),
    "offline_note": (
        "Offline mode sends no requests. It records skipped checks and lets you add optional network context.",
        "حالت آفلاین هیچ درخواستی نمی‌فرستد. بررسی‌های انجام‌نشده ثبت می‌شوند و می‌توانید اطلاعات کلی شبکه را به‌دلخواه اضافه کنید.",
    ),
    "lookup_note": (
        "The optional lookup estimates the public network country and provider. It can reflect an intermediary and does not verify where you are.",
        "بررسی اختیاری، کشور و اپراتورِ اتصالِ خروجی را تخمین می‌زند. ممکن است شبکهٔ یک واسطه را نشان دهد و محل حضور شما را تأیید نمی‌کند.",
    ),
    "contact": ("Submission email", "ایمیل دریافت گزارش"),
    "contact_missing": (
        "See the project README for the submission address.",
        "برای نشانی ارسال گزارش، فایل README پروژه را ببینید.",
    ),
    "destinations": ("Services in this release", "سرویس‌های این نسخه"),
    "unconfigured": (
        "This release has no online test services configured. You can prepare an offline report.",
        "برای این نسخه سرویسی برای بررسی برخط تنظیم نشده است. می‌توانید گزارش آفلاین بسازید.",
    ),
    "proxy": (
        "A system proxy setting prevents this tool’s online tests. Offline mode is available.",
        "به‌دلیل تنظیم پروکسی سیستم، بررسی برخط این ابزار در دسترس نیست. می‌توانید از حالت آفلاین استفاده کنید.",
    ),
    "consent": ("I consent to preparing this diagnostic report", "با تهیهٔ این گزارش عیب‌یابی موافقم"),
    "consent_prompt": ("Prepare a report with the fields described above? [y/N]", "گزارش را با داده‌های توضیح‌داده‌شده تهیه می‌کنید؟ [بله/خیر]"),
    "choose_online": ("Run the listed online tests? [y/N]", "بررسی‌های برخطِ فهرست‌شده انجام شوند؟ [بله/خیر]"),
    "lookup": ("Optional network verification", "بررسی اختیاری شبکه"),
    "choose_lookup": ("Contact the optional verification service? [y/N]", "به سرویس بررسی اختیاری شبکه متصل می‌شوید؟ [بله/خیر]"),
    "online": ("Run online diagnostics", "اجرای بررسی برخط"),
    "offline": ("Prepare offline report", "تهیهٔ گزارش آفلاین"),
    "verifying": ("Checking the public network", "در حال بررسی شبکهٔ خروجی"),
    "verify_unavailable": ("The verification service returned no usable result. You can still prepare a report.", "سرویس بررسی شبکه نتیجهٔ قابل استفاده‌ای نداد. همچنان می‌توانید گزارش تهیه کنید."),
    "continue_online": ("Continue with online checks", "ادامهٔ بررسی برخط"),
    "continue_offline": ("Continue offline", "ادامه به‌صورت آفلاین"),
    "continue_prompt": ("Continue with the listed online checks? [y/N]", "بررسی‌های برخطِ فهرست‌شده ادامه پیدا کنند؟ [بله/خیر]"),
    "working": ("Collecting diagnostic results", "در حال گردآوری نتایج عیب‌یابی"),
    "stop": ("Stop checks", "توقف بررسی‌ها"),
    "stopping": ("Stopping the current check", "در حال توقف بررسی جاری"),
    "review": ("Review ZIP contents", "مرور محتوای ZIP"),
    "report_counts": (
        "{ran} checks attempted · {ok} completed successfully · {skipped} skipped",
        "{ran} بررسی آغاز شد · {ok} موفق بود · {skipped} انجام نشد",
    ),
    "details": ("The box below shows the complete JSON file that will go into the ZIP.", "کادر زیر فایل کامل JSON را نشان می‌دهد که در ZIP قرار می‌گیرد."),
    "provider": ("Provider network number (ASN)", "شمارهٔ شبکهٔ اپراتور (ASN)"),
    "omit_provider": ("Leave provider out", "اپراتور در گزارش ثبت نشود"),
    "lookup_provider": ("Use the lookup result", "استفاده از نتیجهٔ بررسی شبکه"),
    "manual_provider": ("Enter an ASN", "وارد کردن ASN"),
    "reported_isp": ("Reported provider (optional)", "اپراتور اعلام‌شده (اختیاری)"),
    "provider_prompt": ("Enter your provider name or ASN, or press Enter to omit.", "نام اپراتور یا شمارهٔ ASN را وارد کنید یا خالی بگذارید."),
    "invalid_provider": ("Use a catalog name or a network number such as AS12345.", "نامی از فهرست اپراتورها یا شماره‌ای مانند AS12345 وارد کنید."),
    "share_lookup": ("Include the observed network number in your ZIP? [y/N]", "شمارهٔ شبکهٔ مشاهده‌شده در فایل ZIP قرار گیرد؟ [بله/خیر]"),
    "region": ("Region or province (optional)", "منطقه یا استان (اختیاری)"),
    "region_prompt": ("Enter a region, province name or code, or press Enter to omit.", "منطقه، نام یا کد استان را وارد کنید یا خالی بگذارید."),
    "omit_region": ("Leave location out", "موقعیت در گزارش ثبت نشود"),
    "invalid_region": ("Choose a region or province listed by --list-locations.", "منطقه یا استانی از فهرست --list-locations انتخاب کنید."),
    "capture_add": ("Summarize saved capture", "خلاصه‌کردن ضبط ذخیره‌شده"),
    "capture_remove": ("Remove packet summary", "حذف خلاصهٔ بسته‌ها"),
    "capture_unavailable": (
        "No packet summary was added. Check that TShark is installed and the file covers this diagnostic session.",
        "خلاصهٔ بسته‌ها اضافه نشد. نصب TShark و پوشش این نوبت عیب‌یابی در فایل ضبط را بررسی کنید.",
    ),
    "save": ("Save ZIP", "ذخیرهٔ ZIP"),
    "save_prompt": ("Save this ZIP locally? [y/N]", "فایل ZIP روی این دستگاه ذخیره شود؟ [بله/خیر]"),
    "path_prompt": ("ZIP path [filtering-report.zip]", "مسیر ذخیرهٔ ZIP [filtering-report.zip]"),
    "saved": ("ZIP saved locally. Share a copy only if you choose.", "ZIP روی دستگاه ذخیره شد. در صورت تمایل خودتان یک نسخه را به اشتراک بگذارید."),
    "save_error": ("The ZIP could not be saved. Check the folder and choose a filename that does not already exist.", "ZIP ذخیره نشد. پوشه را بررسی کنید و نام تازه‌ای برای فایل انتخاب کنید."),
    "restart": ("Clear results and start over", "پاک کردن نتایج و شروع دوباره"),
    "discarded": ("Session discarded.", "این نوبت کنار گذاشته شد."),
    "profile_error": ("The bundled diagnostic profile could not be read.", "پیکربندی عیب‌یابی این نسخه خوانده نشد."),
    "run_error": ("The diagnostics ended without a report. You can start a new session.", "بررسی‌ها بدون گزارش پایان یافتند. می‌توانید نوبت تازه‌ای آغاز کنید."),
    "network_status": ("Network verification result", "نتیجهٔ بررسی شبکه"),
    "consistent": ("Consistent with an Iranian network", "همخوان با یک شبکه در ایران"),
    "different": ("A different network was indicated", "شبکه‌ای متفاوت تشخیص داده شد"),
    "unavailable": ("Verification unavailable", "بررسی شبکه در دسترس نبود"),
    "skipped": ("Verification skipped", "بررسی شبکه انجام نشد"),
    "domestic": ("Domestic service", "سرویس داخلی"),
    "international": ("International service", "سرویس خارج از ایران"),
    "request": ("HTTPS request", "درخواست HTTPS"),
    "transfer": ("Short download", "دانلود کوتاه"),
    "north": ("North", "شمال"),
    "central": ("Central", "مرکز"),
    "south": ("South", "جنوب"),
    "east": ("East", "شرق"),
    "west": ("West", "غرب"),
}


def default_language():
    code = locale.getlocale()[0] or ""
    return "fa" if code.lower().startswith(("fa", "persian")) else "en"


def translate(language, key):
    return STRINGS[key][int(language == "fa")]
