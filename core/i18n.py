from flask import session

import config

CATEGORIES = [
    "Shirt",
    "T-Shirt",
    "Jeans",
    "Kurta / Ethnic",
    "Suit / Saree",
    "Jacket / Hoodie",
    "Kids Wear",
    "Other",
]

CATEGORY_LABELS = {
    "en": {
        "Shirt": "Shirt",
        "T-Shirt": "T-Shirt",
        "Jeans": "Jeans",
        "Kurta / Ethnic": "Kurta / Ethnic",
        "Suit / Saree": "Suit / Saree",
        "Jacket / Hoodie": "Jacket / Hoodie",
        "Kids Wear": "Kids Wear",
        "Other": "Other",
    },
    "hi": {
        "Shirt": "शर्ट",
        "T-Shirt": "टी-शर्ट",
        "Jeans": "जींस",
        "Kurta / Ethnic": "कुर्ता / एथनिक",
        "Suit / Saree": "सूट / साड़ी",
        "Jacket / Hoodie": "जैकेट / हुडी",
        "Kids Wear": "बच्चों के कपड़े",
        "Other": "अन्य",
    },
    "pa": {
        "Shirt": "ਸ਼ਰਟ",
        "T-Shirt": "ਟੀ-ਸ਼ਰਟ",
        "Jeans": "ਜੀਨਸ",
        "Kurta / Ethnic": "ਕੁਰਤਾ / ਐਥਨਿਕ",
        "Suit / Saree": "ਸੂਟ / ਸਾੜੀ",
        "Jacket / Hoodie": "ਜੈਕੇਟ / ਹੁੱਡੀ",
        "Kids Wear": "ਬੱਚਿਆਂ ਦੇ ਕੱਪੜੇ",
        "Other": "ਹੋਰ",
    },
}

TRANSLATIONS = {
    "en": {
        "app_name": config.APP_NAME,
        "lang_aria": "Select Language",
        "category_label": "Category",
        "all_categories_option": "All Categories",
        "owner_label": "Owner",
        "area_label": "Area",
        "phone_label": "Phone",
        "size_label": "Size",
        "color_label": "Color",
        "in_stock_badge": "In Stock",
        "out_of_stock_badge": "Out of Stock",
    },
    "hi": {
        "app_name": config.APP_NAME,
        "lang_aria": "भाषा चुनें",
        "category_label": "कैटेगरी",
        "all_categories_option": "सभी कैटेगरी",
        "owner_label": "मालिक",
        "area_label": "क्षेत्र",
        "phone_label": "फ़ोन",
        "size_label": "साइज़",
        "color_label": "रंग",
        "in_stock_badge": "उपलब्ध",
        "out_of_stock_badge": "स्टॉक खत्म",
    },
    "pa": {
        "app_name": config.APP_NAME,
        "lang_aria": "ਭਾਸ਼ਾ ਚੁਣੋ",
        "category_label": "ਸ਼੍ਰੇਣੀ",
        "all_categories_option": "ਸਾਰੀਆਂ ਸ਼੍ਰੇਣੀਆਂ",
        "owner_label": "ਮਾਲਕ",
        "area_label": "ਇਲਾਕਾ",
        "phone_label": "ਫ਼ੋਨ",
        "size_label": "ਸਾਈਜ਼",
        "color_label": "ਰੰਗ",
        "in_stock_badge": "ਉਪਲਬਧ",
        "out_of_stock_badge": "ਸਟਾਕ ਖ਼ਤਮ",
    },
}


def register_translations(module_translations):
    """Lets each module bring its own EN/HI/PA labels without editing core/i18n.py."""
    for lang_code, entries in module_translations.items():
        if lang_code not in TRANSLATIONS:
            TRANSLATIONS[lang_code] = {}
        TRANSLATIONS[lang_code].update(entries)


def get_lang():
    lang = session.get("lang", config.DEFAULT_LANGUAGE)
    return lang if lang in TRANSLATIONS else "en"


def tr(key, **fmt):
    lang = get_lang()
    text = TRANSLATIONS.get(lang, {}).get(key, TRANSLATIONS["en"].get(key, key))
    return text.format(**fmt) if fmt else text


def inject_template_i18n():
    lang = get_lang()
    return {
        "lang": lang,
        "t": TRANSLATIONS[lang],
        "cat_labels": CATEGORY_LABELS[lang],
        "app_version": config.APP_VERSION,
    }
