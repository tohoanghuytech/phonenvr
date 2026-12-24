# Translating the interface

The interface is available in Vietnamese and English. Adding a language means adding one file.

## Add a language

1. Copy `src/static/lang-en.json` to `src/static/lang-<code>.json`, for example `lang-ja.json`. The code has two or three small letters.
2. Change `_name` to the name of the language as its speakers write it, for example `"_name": "日本語"`.
3. Translate the text on the **right** of each line. Do not change the left side: it is the Vietnamese text from the program and works as the key.
4. Try it without any camera: `python3 mock/server.py src/index.html`, open http://127.0.0.1:8765, then choose the language in **Settings › Accounts**.
5. Run `node tools/i18n-extract.js` (needs `npm ci` once) and open a pull request.

The language appears in the menu by itself. You do not have to finish everything at once: missing texts are shown in English.

## Rules

- Keep `{0}`, `{1}`… They stand for a number, a name or a time. You may change their order.
- Keep tags such as `<b>…</b>` and `<code>…</code>`.
- Keep the names of buttons the same everywhere they are mentioned.
- Short texts are often buttons on a phone. Keep them short.

## When a text stays in Vietnamese

Open the browser console and type `I18N.missing`. It lists the texts seen so far that have no translation. Camera, group and viewer names are never translated.

`node tools/i18n-extract.js` compares all texts in the code with every language file. Vietnamese words without accents cannot be detected automatically: `--ascii` lists the candidates, and the ones in use are in a word list in that script.

## Which language is shown

1. The one chosen on this device (Settings › Accounts, or the menu on the sign-in page).
2. The one chosen by the administrator. It is also used for Telegram messages.
3. The language of the browser.
4. English.

The Android TV app, the server log and the messages of the command line tools are not translated yet.
