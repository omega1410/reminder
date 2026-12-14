import tkinter as tk
from tkinter import ttk, messagebox
import threading
import time
import json
import os
import sys
import traceback
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta
from win11toast import toast
import pystray
from PIL import Image, ImageDraw
import winreg

CONFIG_FILE = "reminder_config.json"
LOG_FILE = "reminder_debug.log"
AUMID = "Reminder"

stop_event = threading.Event()
reminders_lock = threading.Lock()

REPEAT_LABELS = {
    "none": "Один раз",
    "daily": "Каждый день",
    "weekly": "Каждую неделю",
    "monthly": "Каждый месяц",
}
DATE_FMT = "%d.%m.%Y"
TIME_FMT = "%H:%M"
STORAGE_FMT = "%Y-%m-%d %H:%M"

# ---------- Цвета ----------
BG = "#f5f7fa"
CARD = "#ffffff"
ACCENT = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
DANGER = "#dc2626"
DANGER_HOVER = "#b91c1c"
TEXT = "#1f2937"
MUTED = "#6b7280"
BORDER = "#e5e7eb"
ROW_ALT = "#f9fafb"
GRAY = "#9ca3af"


def log(msg):
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 500_000:
            os.remove(LOG_FILE)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except Exception:
        pass


def ensure_aumid_registered(aumid=AUMID, display_name="Reminder"):
    try:
        key_path = rf"Software\Classes\AppUserModelId\{aumid}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
        settings_path = (
            rf"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings\{aumid}"
        )
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, settings_path) as key:
            winreg.SetValueEx(key, "Enabled", 0, winreg.REG_DWORD, 1)
        log(f"AUMID '{aumid}' зарегистрирован")
    except Exception as e:
        log(f"Ошибка регистрации AUMID: {e}")


def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and "reminders" in data:
                    for r in data["reminders"]:
                        r.setdefault("repeat", "none")
                        r.setdefault("fired", False)
                        r.setdefault("title", "Напоминание")
                        r.setdefault("message", "")
                    return data
        except (json.JSONDecodeError, OSError) as e:
            log(f"Ошибка чтения конфига: {e}")
    return {"reminders": []}


def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def next_id(reminders):
    return max((r.get("id", 0) for r in reminders), default=0) + 1


def next_occurrence(dt, repeat):
    if repeat == "daily":
        return dt + timedelta(days=1)
    if repeat == "weekly":
        return dt + timedelta(weeks=1)
    if repeat == "monthly":
        try:
            return dt + relativedelta(months=1)
        except Exception:
            return dt + timedelta(days=30)
    return None


def send_notification(title, message):
    try:
        log(f"Отправка уведомления: {title} | {message}")
        toast(title, message, duration="long", app_id=AUMID)
        log("Уведомление отправлено в API")
    except Exception as e:
        log(f"Ошибка отправки уведомления: {e}\n{traceback.format_exc()}")


def reminder_loop():
    log("reminder_loop запущен")
    while not stop_event.is_set():
        if stop_event.wait(5):
            break
        try:
            now = datetime.now()
            with reminders_lock:
                cfg = load_config()
                changed = False
                for r in cfg["reminders"]:
                    if r.get("fired"):
                        continue
                    try:
                        target = datetime.strptime(r["time"], STORAGE_FMT)
                    except (KeyError, ValueError) as e:
                        log(f"Некорректное время id={r.get('id')}: {e}")
                        continue
                    if target <= now:
                        log(f"Сработало id={r.get('id')} на {target}")
                        send_notification(
                            r.get("title", "Напоминание"), r.get("message", "")
                        )
                        repeat = r.get("repeat", "none")
                        if repeat == "none":
                            r["fired"] = True
                        else:
                            nxt = next_occurrence(target, repeat)
                            while nxt is not None and nxt <= now:
                                nxt = next_occurrence(nxt, repeat)
                            r["time"] = nxt.strftime(STORAGE_FMT)
                            r["fired"] = False
                            log(f"Перенесено на {r['time']} (repeat={repeat})")
                        changed = True
                if changed:
                    save_config(cfg)
        except Exception as e:
            log(f"Ошибка в reminder_loop: {e}\n{traceback.format_exc()}")
    log("reminder_loop завершён")


def create_tray_icon():
    img = Image.new("RGB", (64, 64), color=ACCENT)
    draw = ImageDraw.Draw(img)
    draw.text((24, 20), "R", fill="white")

    def on_settings(icon, item):
        root.after(0, show_settings_window)

    def on_quit(icon, item):
        stop_event.set()
        icon.stop()
        root.after(0, root.destroy)

    menu = pystray.Menu(
        pystray.MenuItem("Настройки", on_settings), pystray.MenuItem("Выход", on_quit)
    )
    icon = pystray.Icon("reminder", img, "Напоминания", menu)
    icon.run()


# ---------- Стили ----------


def apply_styles(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(
        "Modern.Treeview",
        background=CARD,
        foreground=TEXT,
        rowheight=32,
        fieldbackground=CARD,
        borderwidth=0,
        font=("Segoe UI", 10),
    )
    style.configure(
        "Modern.Treeview.Heading",
        background=BG,
        foreground=MUTED,
        relief="flat",
        font=("Segoe UI", 9, "bold"),
    )
    style.map(
        "Modern.Treeview",
        background=[("selected", "#dbeafe")],
        foreground=[("selected", TEXT)],
    )
    style.map("Modern.Treeview.Heading", background=[("active", BORDER)])

    style.configure(
        "TCombobox",
        fieldbackground=CARD,
        background=CARD,
        foreground=TEXT,
        arrowcolor=MUTED,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
    )


def make_button(parent, text, command, kind="default", width=None):
    if kind == "primary":
        bg, fg, hover = ACCENT, "white", ACCENT_HOVER
    elif kind == "danger":
        bg, fg, hover = DANGER, "white", DANGER_HOVER
    else:
        bg, fg, hover = CARD, TEXT, BG

    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover,
        activeforeground=fg,
        relief="flat",
        bd=0,
        font=("Segoe UI", 10),
        cursor="hand2",
        padx=14,
        pady=7,
    )
    if width:
        btn.config(width=width)
    btn.bind("<Enter>", lambda e: btn.config(bg=hover))
    btn.bind("<Leave>", lambda e: btn.config(bg=bg))
    return btn


# ---------- UI ----------


def build_settings_ui(root):
    root.title("Напоминания")
    root.geometry("780x700")
    root.minsize(700, 600)
    root.configure(bg=BG)

    header = tk.Frame(root, bg=BG)
    header.pack(fill="x", padx=18, pady=(16, 8))
    tk.Label(
        header, text="⏰  Напоминания", bg=BG, fg=TEXT, font=("Segoe UI", 16, "bold")
    ).pack(side="left")
    counter_label = tk.Label(header, text="", bg=BG, fg=MUTED, font=("Segoe UI", 10))
    counter_label.pack(side="right", pady=(6, 0))

    # Кнопки внизу — фиксируем ДО таблицы и формы
    btns = tk.Frame(root, bg=BG)
    btns.pack(side="bottom", fill="x", padx=18, pady=(0, 16))

    # Форма — над кнопками
    form_card = tk.Frame(
        root, bg=CARD, highlightbackground=BORDER, highlightthickness=1
    )
    form_card.pack(side="bottom", fill="x", padx=18, pady=(0, 12))

    # Таблица — занимает оставшееся место сверху
    table_card = tk.Frame(
        root, bg=CARD, highlightbackground=BORDER, highlightthickness=1
    )
    table_card.pack(side="top", fill="both", expand=True, padx=18, pady=(0, 12))

    columns = ("time", "repeat", "title", "message", "status")
    tree = ttk.Treeview(
        table_card,
        columns=columns,
        show="headings",
        height=6,
        selectmode="browse",
        style="Modern.Treeview",
    )
    tree.heading("time", text="Время")
    tree.heading("repeat", text="Повтор")
    tree.heading("title", text="Заголовок")
    tree.heading("message", text="Текст")
    tree.heading("status", text="Статус")
    tree.column("time", width=160, anchor="center")
    tree.column("repeat", width=130, anchor="center")
    tree.column("title", width=130)
    tree.column("message", width=200)
    tree.column("status", width=100, anchor="center")

    vsb = ttk.Scrollbar(table_card, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=vsb.set)
    tree.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
    vsb.pack(side="right", fill="y", padx=(0, 1), pady=1)

    # --- Форма ---
    form_inner = tk.Frame(form_card, bg=CARD)
    form_inner.pack(fill="x", padx=16, pady=14)

    tk.Label(
        form_inner,
        text="Данные напоминания",
        bg=CARD,
        fg=TEXT,
        font=("Segoe UI", 11, "bold"),
    ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 10))

    def label(parent, text, row, col):
        tk.Label(parent, text=text, bg=CARD, fg=MUTED, font=("Segoe UI", 9)).grid(
            row=row, column=col, sticky="w", pady=(0, 2)
        )

    def entry(parent, var, row, col, width=20, colspan=1):
        e = tk.Entry(
            parent,
            textvariable=var,
            width=width,
            bg=BG,
            fg=TEXT,
            relief="flat",
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            highlightthickness=1,
            font=("Segoe UI", 10),
            insertbackground=TEXT,
        )
        e.grid(
            row=row,
            column=col,
            columnspan=colspan,
            sticky="we",
            padx=(0, 12),
            pady=(0, 10),
            ipady=4,
        )
        return e

    label(form_inner, "Дата", 1, 0)
    date_var = tk.StringVar(value=datetime.now().strftime(DATE_FMT))
    entry(form_inner, date_var, 2, 0, width=14)

    label(form_inner, "Время", 1, 1)
    time_var = tk.StringVar(value=datetime.now().strftime(TIME_FMT))
    entry(form_inner, time_var, 2, 1, width=8)

    label(form_inner, "Повтор", 1, 2)
    repeat_var = tk.StringVar(value=REPEAT_LABELS["none"])
    ttk.Combobox(
        form_inner,
        textvariable=repeat_var,
        state="readonly",
        values=list(REPEAT_LABELS.values()),
        width=18,
        font=("Segoe UI", 10),
    ).grid(row=2, column=2, sticky="w", padx=(0, 12), pady=(0, 10), ipady=4)

    label(form_inner, "Заголовок", 3, 0)
    title_var = tk.StringVar(value="Напоминание")
    entry(form_inner, title_var, 4, 0, width=50, colspan=4)

    label(form_inner, "Текст", 5, 0)
    msg_var = tk.StringVar(value="")
    entry(form_inner, msg_var, 6, 0, width=50, colspan=4)

    form_inner.columnconfigure(0, weight=2)
    form_inner.columnconfigure(1, weight=1)
    form_inner.columnconfigure(2, weight=2)

    editing_id = {"value": None}
    add_button = make_button(btns, "＋  Добавить", lambda: None, "primary")
    cancel_button = make_button(btns, "Отмена", lambda: None, "default")
    cancel_button.config(state="disabled", fg=GRAY)

    def reset_form():
        editing_id["value"] = None
        date_var.set(datetime.now().strftime(DATE_FMT))
        time_var.set(datetime.now().strftime(TIME_FMT))
        repeat_var.set(REPEAT_LABELS["none"])
        title_var.set("Напоминание")
        msg_var.set("")
        add_button.config(text="＋  Добавить")
        cancel_button.config(state="disabled", fg=GRAY)

    def load_into_form(reminder):
        editing_id["value"] = reminder["id"]
        try:
            dt = datetime.strptime(reminder["time"], STORAGE_FMT)
            date_var.set(dt.strftime(DATE_FMT))
            time_var.set(dt.strftime(TIME_FMT))
        except (KeyError, ValueError):
            pass
        repeat_key = reminder.get("repeat", "none")
        repeat_var.set(REPEAT_LABELS.get(repeat_key, REPEAT_LABELS["none"]))
        title_var.set(reminder.get("title", "Напоминание"))
        msg_var.set(reminder.get("message", ""))
        add_button.config(text="✓  Сохранить изменения")
        cancel_button.config(state="normal", fg=TEXT)

    def refresh_list():
        tree.delete(*tree.get_children())
        cfg = load_config()
        reminders = sorted(cfg["reminders"], key=lambda x: x.get("time", ""))
        counter_label.config(text=f"Всего: {len(reminders)}")
        for idx, r in enumerate(reminders):
            try:
                dt = datetime.strptime(r["time"], STORAGE_FMT)
                time_str = dt.strftime(DATE_FMT + " " + TIME_FMT)
            except (KeyError, ValueError):
                time_str = r.get("time", "")
            repeat = r.get("repeat", "none")
            status = "● Отправлено" if r.get("fired") else "● Ожидает"
            tree.insert(
                "",
                "end",
                iid=str(r["id"]),
                values=(
                    time_str,
                    REPEAT_LABELS.get(repeat, repeat),
                    r.get("title", ""),
                    r.get("message", ""),
                    status,
                ),
                tags=("alt" if idx % 2 else "even",),
            )
        tree.tag_configure("even", background=CARD)
        tree.tag_configure("alt", background=ROW_ALT)

    def parse_form():
        d_str = date_var.get().strip()
        t_str = time_var.get().strip()
        try:
            dt = datetime.strptime(f"{d_str} {t_str}", DATE_FMT + " " + TIME_FMT)
        except ValueError:
            messagebox.showerror(
                "Ошибка",
                "Неверный формат даты или времени.\n"
                "Дата: ДД.ММ.ГГГГ (например, 15.12.2026)\n"
                "Время: ЧЧ:ММ (например, 14:30)",
            )
            return None
        repeat_label = repeat_var.get()
        repeat_key = next(
            (k for k, v in REPEAT_LABELS.items() if v == repeat_label), "none"
        )
        return dt, repeat_key

    def save_reminder():
        parsed = parse_form()
        if parsed is None:
            return
        dt, repeat_key = parsed

        if repeat_key == "none" and dt <= datetime.now():
            if not messagebox.askyesno(
                "Внимание", "Это время уже прошло. Всё равно сохранить?"
            ):
                return

        title = title_var.get().strip() or "Напоминание"
        message = msg_var.get().strip()

        with reminders_lock:
            cfg = load_config()
            if editing_id["value"] is not None:
                for r in cfg["reminders"]:
                    if r.get("id") == editing_id["value"]:
                        r["time"] = dt.strftime(STORAGE_FMT)
                        r["repeat"] = repeat_key
                        r["title"] = title
                        r["message"] = message
                        r["fired"] = False
                        break
            else:
                cfg["reminders"].append(
                    {
                        "id": next_id(cfg["reminders"]),
                        "time": dt.strftime(STORAGE_FMT),
                        "title": title,
                        "message": message,
                        "repeat": repeat_key,
                        "fired": False,
                    }
                )
            save_config(cfg)

        reset_form()
        refresh_list()

    def edit_selected():
        sel = tree.selection()
        if not sel:
            messagebox.showinfo("Изменение", "Выберите напоминание в списке")
            return
        target_id = int(sel[0])
        cfg = load_config()
        for r in cfg["reminders"]:
            if r.get("id") == target_id:
                load_into_form(r)
                return

    def delete_selected():
        sel = tree.selection()
        if not sel:
            messagebox.showinfo("Удаление", "Выберите напоминание в списке")
            return
        ids = {int(i) for i in sel}
        with reminders_lock:
            cfg = load_config()
            cfg["reminders"] = [r for r in cfg["reminders"] if r.get("id") not in ids]
            save_config(cfg)
        if editing_id["value"] in ids:
            reset_form()
        refresh_list()

    def delete_fired():
        with reminders_lock:
            cfg = load_config()
            cfg["reminders"] = [r for r in cfg["reminders"] if not r.get("fired")]
            save_config(cfg)
        refresh_list()

    add_button.config(command=save_reminder)
    cancel_button.config(command=reset_form)

    add_button.pack(side="left")
    make_button(btns, "✎  Изменить", edit_selected).pack(side="left", padx=(8, 0))
    cancel_button.pack(side="left", padx=(8, 0))
    make_button(btns, "🗑  Удалить", delete_selected, "danger").pack(
        side="left", padx=(8, 0)
    )
    make_button(btns, "Очистить отправленные", delete_fired).pack(
        side="left", padx=(8, 0)
    )
    make_button(btns, "⟳  Обновить", refresh_list).pack(side="right")

    def auto_refresh():
        if root.winfo_exists():
            refresh_list()
            root.after(10000, auto_refresh)

    root.after(10000, auto_refresh)

    return refresh_list


def show_settings_window():
    """Разворачивает главное окно и поднимает его поверх остальных."""
    try:
        root.deiconify()
        root.state("normal")
        root.lift()
        root.attributes("-topmost", True)
        root.focus_force()
        root.after(300, lambda: root.attributes("-topmost", False))
        refresh_list()
    except tk.TclError:
        pass


if __name__ == "__main__":
    ensure_aumid_registered()

    root = tk.Tk()
    apply_styles(root)
    refresh_list = build_settings_ui(root)

    def on_close_root():
        root.withdraw()

    root.protocol("WM_DELETE_WINDOW", on_close_root)

    threading.Thread(target=reminder_loop, daemon=True).start()
    threading.Thread(target=create_tray_icon, daemon=True).start()

    root.mainloop()
    stop_event.set()
    log("Приложение завершено")
