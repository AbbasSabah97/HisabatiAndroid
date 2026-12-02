# -*- coding: utf-8 -*-
"""حساباتي - أندرويد (Kivy + SQLite). واجهة مطابقة لتطبيق الآيفون (ألوان وأزرار وتخطيط)، ومزامنة عبر Google Drive."""
import os, sqlite3, datetime, json, threading
from arfix import font_chars, safe_text
import syncdb
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.core.text import LabelBase
from kivy.metrics import dp, sp
from kivy.graphics import Color, RoundedRectangle, Line, Rectangle
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.spinner import Spinner, SpinnerOption
from kivy.uix.textinput import TextInput
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.widget import Widget
from kivy.uix.behaviors import ButtonBehavior
from kivy.utils import get_color_from_hex as hx
try:
    import arabic_reshaper
    from bidi.algorithm import get_display

    def _ar(t):
        return get_display(arabic_reshaper.reshape(str(t)))
except ImportError:
    def _ar(t):
        return str(t)

try:  # واجهات أندرويد: اختيار ملف Drive (Storage Access Framework) والطباعة
    from jnius import autoclass, cast
    from android import activity as android_activity
    from android.runnable import run_on_ui_thread
    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    Intent = autoclass("android.content.Intent")
    Uri = autoclass("android.net.Uri")
    BufferedReader = autoclass("java.io.BufferedReader")
    InputStreamReader = autoclass("java.io.InputStreamReader")
    OutputStreamWriter = autoclass("java.io.OutputStreamWriter")
    WebView = autoclass("android.webkit.WebView")
    ANDROID = True
except Exception:
    ANDROID = False
RC_PICK, RC_SAVE, RC_RESTORE = 4101, 4102, 4103

HERE = os.path.dirname(os.path.abspath(__file__))
REG = next((p for p in (os.path.join(HERE, "fonts", "IBMPlexSansArabic-Regular.ttf"), "/system/fonts/NotoNaskhArabic-Regular.ttf") if os.path.exists(p)), None)
BOLD = next((p for p in (os.path.join(HERE, "fonts", "IBMPlexSansArabic-Bold.ttf"), REG) if p and os.path.exists(p)), REG)
if REG:
    LabelBase.register(name="UI", fn_regular=REG, fn_bold=BOLD)
    FONT = "UI"
else:
    FONT = "Roboto"
GLYPHS = font_chars(REG) if REG else None


def ar(t):
    return safe_text(_ar(t), GLYPHS)


# ألوان تطبيق الآيفون بالضبط
NAVY, IND, GOLD, BG = hx("#1e1b4b"), hx("#4338ca"), hx("#d4a017"), hx("#f1f2fb")
RED, GRN, INK, BORDER = hx("#dc2626"), hx("#16a34a"), hx("#1e1b4b"), hx("#a5b4fc")
GRAY, LBL, ROW_I, ROW_E, YEL, YELT, WHITE = hx("#6b7280"), hx("#4b5563"), hx("#dcfce7"), hx("#fee2e2"), hx("#fffbeb"), hx("#92400e"), (1, 1, 1, 1)
MONTHS = ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب", "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"]
MR = [ar(m) for m in MONTHS]
CATS = ["طعام", "سكن وإيجار", "مواصلات", "فواتير وخدمات", "صحة", "تعليم", "ترفيه", "ملابس", "أخرى"]
SOURCES = ["الراتب", "مكافأة", "أعمال حرة", "أخرى"]
db = None


def Q(sql, a=()):
    return db.execute(sql, a).fetchall()


def X(sql, a=()):
    db.execute(sql, a)
    db.commit()


def fmt(n):
    return f"{round(n):,}"


def numfilter(sub, from_undo):
    m = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
    return "".join(c for c in sub.translate(m) if c.isdigit() or c == ".")


class SafIO:
    """قراءة/كتابة ملف عبر Storage Access Framework (يعمل مع Google Drive)."""
    def _cr(self):
        return PythonActivity.mActivity.getContentResolver()

    def info(self, us):
        uri = Uri.parse(us)
        name, size = "", -1
        try:
            c = self._cr().query(uri, None, None, None, None)
            if c is not None:
                if c.moveToFirst():
                    i, j = c.getColumnIndex("_display_name"), c.getColumnIndex("_size")
                    name = c.getString(i) if i >= 0 else ""
                    size = c.getLong(j) if (j >= 0 and not c.isNull(j)) else -1
                c.close()
        except Exception:
            pass
        return {"name": name, "size": size, "authority": uri.getAuthority() or ""}

    def read(self, us):
        ins = self._cr().openInputStream(Uri.parse(us))
        rd = BufferedReader(InputStreamReader(ins, "UTF-8"))
        out, line = [], rd.readLine()
        while line is not None:
            out.append(line)
            line = rd.readLine()
        rd.close()
        return "\n".join(out)

    def write(self, us, text, old_len):
        data = text.encode("utf-8")
        JString = autoclass("java.lang.String")
        last = None
        for mode, truncates in (("wt", True), ("rwt", True), ("w", False)):
            try:
                o = self._cr().openOutputStream(Uri.parse(us), mode)
            except Exception as e:
                last = e
                continue
            payload = data if truncates else data + b" " * max(0, old_len - len(data))
            o.write(JString(payload.decode("utf-8")).getBytes("UTF-8"))
            o.flush()
            o.close()
            return mode
        raise last or RuntimeError("تعذّر فتح الملف للكتابة")


IO = SafIO()


def read_text(us):
    return IO.read(us)


def write_text(us, text):
    return IO.write(us, text, 0)


# ---------- عناصر الواجهة (مطابقة لـ CSS تطبيق الآيفون) ----------
def paint(w, bg, r=0, bd=None, bw=2, radii=None):
    with w.canvas.before:
        Color(*bg)
        rr = RoundedRectangle(pos=w.pos, size=w.size, radius=radii or [dp(r)])
        if bd:
            Color(*bd)
            ln = Line(rounded_rectangle=(w.x, w.y, w.width, w.height, dp(r)), width=dp(bw) / 2)

    def upd(*_):
        rr.pos, rr.size = w.pos, w.size
        if bd:
            ln.rounded_rectangle = (w.x, w.y, w.width, w.height, dp(r))
    w.bind(pos=upd, size=upd)


class Txt(Label):
    def __init__(self, text="", size=14, color=INK, bold=False, align="right", auto=True, **k):
        super().__init__(text=ar(text), font_name=FONT, font_size=sp(size), color=color, bold=bold, halign=align, valign="middle", **k)
        self.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        if auto:
            self.size_hint_y = None
            self.bind(texture_size=lambda i, ts: setattr(i, "height", ts[1] + dp(2)))

    def set(self, t):
        self.text = ar(t)


class PBtn(ButtonBehavior, Label):
    def __init__(self, text, bg, fg=WHITE, r=12, size=15, cb=None, **k):
        super().__init__(text=ar(text), font_name=FONT, font_size=sp(size), color=fg, bold=True, **k)
        paint(self, bg, r)
        if cb:
            self.bind(on_release=lambda *_: cb())
        self.bind(on_press=lambda *_: setattr(self, "opacity", .8), on_release=lambda *_: setattr(self, "opacity", 1))


class Row(ButtonBehavior, BoxLayout):
    pass


class Opt(SpinnerOption):
    def __init__(self, **k):
        super().__init__(**k)
        self.font_name, self.background_normal, self.background_color, self.color = FONT, "", WHITE, INK


class Dd(Spinner):
    def __init__(self, values, text, **k):
        super().__init__(text=text, values=values, font_name=FONT, font_size=sp(14), option_cls=Opt, color=INK,
                         background_normal="", background_down="", background_color=(0, 0, 0, 0), **k)
        paint(self, WHITE, 10, BORDER, 2)


class ArInput(FloatLayout):
    """حقل إدخال يعرض العربية متصلة أثناء الكتابة (الإدخال الفعلي في حقل شفاف، والعرض بنص مُشكَّل)."""
    def __init__(self, hint="", filt=None, numeric=False, **k):
        super().__init__(size_hint_y=None, height=dp(46), **k)
        paint(self, WHITE, 10, BORDER, 2)
        self.hint, self.on = hint, True
        self.lab = Label(font_name=FONT, font_size=sp(15), color=INK, halign="right", valign="middle", padding=(dp(10), 0), shorten=True, shorten_from="left",
                         size_hint=(1, 1), pos_hint={"x": 0, "y": 0})
        self.lab.bind(size=lambda i, s: setattr(i, "text_size", s))
        self.ti = TextInput(multiline=False, opacity=0, input_filter=filt, background_color=(0, 0, 0, 0), foreground_color=(0, 0, 0, 0), cursor_color=(0, 0, 0, 0),
                           size_hint=(1, 1), pos_hint={"x": 0, "y": 0})
        if numeric:
            self.ti.input_type = "number"
        self.add_widget(self.lab)
        self.add_widget(self.ti)
        with self.canvas.after:
            self.cc = Color(*IND[:3], 0)
            self.cr = Rectangle(size=(dp(2), dp(22)))
        self.ti.bind(text=lambda *_: self._sync(), focus=lambda *_: self._sync())
        self.bind(pos=lambda *_: self._sync(), size=lambda *_: self._sync())
        Clock.schedule_interval(self._blink, .5)
        self._sync()

    @property
    def text(self):
        return self.ti.text

    @text.setter
    def text(self, v):
        self.ti.text = v

    def _sync(self):
        t = self.ti.text
        self.lab.text, self.lab.color = (ar(t), INK) if t else (ar(self.hint), GRAY)
        Clock.schedule_once(self._place, 0)

    def _place(self, *_):
        tw = self.lab.texture_size[0] if self.ti.text else 0
        self.cr.pos = (max(self.x + dp(4), self.right - dp(10) - tw - dp(3)), self.center_y - dp(11))

    def _blink(self, dt):
        self.on = not self.on
        self.cc.a = 1 if (self.ti.focus and self.on) else 0


class Sheet(ModalView):
    """ورقة سفلية بيضاء بحواف علوية مستديرة (نفس نافذة تطبيق الآيفون)."""
    def __init__(self, **k):
        super().__init__(size_hint=(1, None), anchor_y="bottom", auto_dismiss=True, background="", background_color=(0, 0, 0, .45), **k)
        self.box = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(4), size_hint=(1, None), pos_hint={"x": 0, "y": 0})
        r = dp(18)
        paint(self.box, WHITE, 18, radii=[(r, r), (r, r), (0, 0), (0, 0)])
        self.box.bind(minimum_height=self._h)
        self.add_widget(self.box)

    def _h(self, i, h):
        i.height = h
        self.height = h

    def label(self, t):
        self.box.add_widget(Widget(size_hint_y=None, height=dp(6)))
        self.box.add_widget(Txt(t, 13, color=LBL))

    def buttons(self, items):
        self.box.add_widget(Widget(size_hint_y=None, height=dp(10)))
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        for text, bg, cb in items:
            row.add_widget(PBtn(text, bg, cb=cb))
        self.box.add_widget(row)


class AccApp(App):
    title = "حساباتي"

    def build(self):
        global db
        Window.clearcolor = BG
        Window.softinput_mode = "below_target"
        db = sqlite3.connect(os.path.join(self.user_data_dir, "accounts.db"))
        self.dbp = os.path.join(self.user_data_dir, "accounts.db")
        self.cfgp = os.path.join(self.user_data_dir, "sync_uri.txt")
        self.syncing = False
        syncdb.init_db(db)
        now = datetime.date.today()
        self.y, self.m = now.year, now.month
        root = BoxLayout(orientation="vertical")
        # --- الترويسة ---
        hd = BoxLayout(size_hint_y=None, height=dp(58), padding=(dp(14), dp(10)), spacing=dp(6))
        paint(hd, NAVY)
        self.sm = Dd(MR, MR[now.month - 1], size_hint_x=None, width=dp(128))
        self.sy = Dd([str(y) for y in range(now.year - 5, now.year + 2)], str(now.year), size_hint_x=None, width=dp(84))
        for w in (self.sm, self.sy):
            w.bind(text=lambda *_: self.pick())
        hd.add_widget(self.sm)
        hd.add_widget(self.sy)
        hd.add_widget(Widget())
        hd.add_widget(Txt("حساباتي", 20, color=WHITE, bold=True, auto=False, size_hint_x=None, width=dp(130)))
        root.add_widget(hd)
        # --- المحتوى ---
        sv = ScrollView(bar_width=0)
        self.col = GridLayout(cols=1, size_hint_y=None, padding=dp(12), spacing=dp(10))
        self.col.bind(minimum_height=self.col.setter("height"))
        cards = BoxLayout(size_hint_y=None, height=dp(66), spacing=dp(8))
        self.cv = {}
        for key, title in (("bal", "المتبقي"), ("exp", "المصروفات"), ("inc", "الدخل")):
            c = BoxLayout(orientation="vertical", padding=(dp(6), dp(10)))
            paint(c, WHITE, 14)
            c.add_widget(Txt(title, 12, color=GRAY, align="center", auto=False))
            self.cv[key] = Txt("0", 18, bold=True, align="center", auto=False)
            c.add_widget(self.cv[key])
            cards.add_widget(c)
        self.col.add_widget(cards)
        cb = BoxLayout(orientation="vertical", size_hint_y=None, padding=dp(12), spacing=dp(8))
        cb.bind(minimum_height=cb.setter("height"))
        paint(cb, WHITE, 14)
        cb.add_widget(Txt("توزيع المصروفات حسب الفئة (الأحمر = تجاوز الميزانية)", 14, bold=True))
        self.chart = BoxLayout(size_hint_y=None, height=dp(150), spacing=dp(6))
        cb.add_widget(self.chart)
        self.ins = Txt("", 13, color=YELT, padding=(dp(8), dp(6)))
        paint(self.ins, YEL, 8)
        cb.add_widget(self.ins)
        self.col.add_widget(cb)
        self.lst = GridLayout(cols=1, size_hint_y=None, spacing=dp(6))
        self.lst.bind(minimum_height=self.lst.setter("height"))
        self.col.add_widget(self.lst)
        self.sb = PBtn("تحديث (Google Drive)", IND, size=15, cb=lambda: self.sync_now(False), size_hint_y=None, height=dp(46))
        self.col.add_widget(self.sb)
        for pair in ((("الميزانيات", self.budgets), ("نسخ احتياطي", self.backup)), (("استعادة نسخة", self.restore_ask), ("طباعة / PDF", self.print_report))):
            r = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(6))
            for text, fn in reversed(pair):
                r.add_widget(PBtn(text, GOLD, fg=NAVY, r=10, cb=fn))
            self.col.add_widget(r)
        self.col.add_widget(Widget(size_hint_y=None, height=dp(8)))
        sv.add_widget(self.col)
        root.add_widget(sv)
        # --- الشريط السفلي ---
        fab = BoxLayout(size_hint_y=None, height=dp(72), padding=(dp(12), dp(10)), spacing=dp(8))
        paint(fab, BG)
        fab.add_widget(PBtn("+ مصروف", RED, r=14, size=16, cb=lambda: self.form("e")))
        fab.add_widget(PBtn("+ دخل / راتب", GRN, r=14, size=16, cb=lambda: self.form("i")))
        root.add_widget(fab)
        if ANDROID:
            android_activity.bind(on_activity_result=self.on_result)
        self.refresh()
        return root

    def pick(self):
        if self.sm.text in MR:
            self.y, self.m = int(self.sy.text), MR.index(self.sm.text) + 1
            self.refresh()

    def ym(self, back=0):
        y, m = self.y, self.m - back
        if m < 1:
            y, m = y - 1, 12
        return f"{y}-{m:02d}"

    def refresh(self):
        m = self.ym()
        inc = Q("SELECT id,d,src,amount,note FROM income WHERE del=0 AND substr(d,1,7)=?", (m,))
        exp = Q("SELECT id,d,cat,amount,note FROM expenses WHERE del=0 AND substr(d,1,7)=?", (m,))
        ti, te = sum(r[3] for r in inc), sum(r[3] for r in exp)
        self.cv["inc"].set(fmt(ti))
        self.cv["inc"].color = GRN
        self.cv["exp"].set(fmt(te))
        self.cv["exp"].color = RED
        self.cv["bal"].set(fmt(ti - te))
        self.cv["bal"].color = GRN if ti >= te else RED
        sql = "SELECT cat,SUM(amount) FROM expenses WHERE del=0 AND substr(d,1,7)=? GROUP BY cat ORDER BY SUM(amount) DESC"
        cur, prv, bud = dict(Q(sql, (m,))), dict(Q(sql, (self.ym(1),))), dict(Q("SELECT cat,lim FROM budgets WHERE del=0"))
        self.chart.clear_widgets()
        if not cur:
            self.chart.add_widget(Txt("لا توجد مصروفات في هذا الشهر", 13, color=GRAY, align="center", auto=False))
        else:
            mx = max(cur.values())
            for c, v in reversed(list(cur.items())):
                col = BoxLayout(orientation="vertical")
                col.add_widget(Txt(fmt(v), 10, align="center", auto=False, size_hint_y=None, height=dp(14)))
                col.add_widget(Widget())
                bar = Widget(size_hint_y=None, height=max(dp(3), dp(150) * .75 * v / mx))
                r = dp(6)
                paint(bar, RED if c in bud and v > bud[c] else IND, 6, radii=[(r, r), (r, r), (0, 0), (0, 0)])
                col.add_widget(bar)
                col.add_widget(Txt(c.split()[0], 10, align="center", auto=False, size_hint_y=None, height=dp(16)))
                self.chart.add_widget(col)
        diff = {c: cur.get(c, 0) - prv.get(c, 0) for c in set(cur) | set(prv)}
        top = max(diff, key=diff.get) if diff else None
        self.ins.set("لا توجد مصروفات في الشهر السابق للمقارنة." if not prv else
                     (f"أكثر فئة ارتفاعاً عن الشهر السابق: {top} (+{fmt(diff[top])})" if top and diff[top] > 0 else "لم يرتفع الإنفاق في أي فئة عن الشهر السابق."))
        self.lst.clear_widgets()
        rows = [("i",) + r for r in inc] + [("e",) + r for r in exp]
        for r in sorted(rows, key=lambda x: (x[2], x[1]), reverse=True):
            k, i, d, c, a, n = r
            row = Row(size_hint_y=None, height=dp(60), padding=dp(12), spacing=dp(8))
            paint(row, ROW_I if k == "i" else ROW_E, 12)
            row.add_widget(Txt(fmt(a), 15, bold=True, align="left", auto=False, size_hint_x=.35))
            side = BoxLayout(orientation="vertical", size_hint_x=.65)
            side.add_widget(Txt(c, 15, auto=False))
            side.add_widget(Txt(f"{d}  {n or ''}", 12, color=GRAY, auto=False))
            row.add_widget(side)
            row.bind(on_release=lambda inst, r=r: self.form(r[0], r[1:]))
            self.lst.add_widget(row)

    def form(self, kind, rec=None):
        inc = kind == "i"
        opts = SOURCES if inc else CATS
        y0, m0, d0 = (rec[1] if rec else datetime.date.today().isoformat()).split("-")
        sh = Sheet()
        sh.box.add_widget(Txt("دخل / راتب" if inc else "مصروف", 18, bold=True))
        sh.label("التاريخ")
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(6))
        sy = Dd(sorted({str(y) for y in range(self.y - 5, self.y + 2)} | {y0}), y0)
        sm = Dd(MR, MR[int(m0) - 1])
        sd = Dd([f"{i:02d}" for i in range(1, 32)], d0)
        for w in (sy, sm, sd):
            row.add_widget(w)
        sh.box.add_widget(row)
        sh.label("المصدر" if inc else "الفئة")
        back = {ar(o): o for o in opts}
        cat = Dd(list(back), ar(rec[2]) if rec else ar(opts[0]), size_hint_y=None, height=dp(46))
        sh.box.add_widget(cat)
        sh.label("المبلغ")
        amt = ArInput("0", numfilter, numeric=True)
        sh.box.add_widget(amt)
        sh.label("ملاحظات")
        note = ArInput("")
        sh.box.add_widget(note)
        if rec:
            amt.text, note.text = str(int(rec[3]) if rec[3] == int(rec[3]) else rec[3]), rec[4] or ""

        def save():
            try:
                a = float(amt.text.replace(",", ""))
                d = f"{sy.text}-{MR.index(sm.text) + 1:02d}-{sd.text}"
                datetime.date.fromisoformat(d)
                assert a > 0
            except (ValueError, AssertionError):
                amt.hint, amt.ti.text = "أدخل مبلغاً صحيحاً وتاريخاً صالحاً", ""
                amt._sync()
                return
            tb, cl = ("income", "src") if inc else ("expenses", "cat")
            if rec:
                X(f"UPDATE {tb} SET d=?,{cl}=?,amount=?,note=? WHERE id=?", (d, back.get(cat.text, cat.text), a, note.text.strip(), rec[0]))
            else:
                X(f"INSERT INTO {tb}(d,{cl},amount,note) VALUES(?,?,?,?)", (d, back.get(cat.text, cat.text), a, note.text.strip()))
            sh.dismiss()
            self.sy.text, self.sm.text = sy.text, sm.text
            self.pick()

        def rm():
            X(f"UPDATE {'income' if inc else 'expenses'} SET del=1 WHERE id=?", (rec[0],))
            sh.dismiss()
            self.refresh()
        items = [("إلغاء", GRAY, sh.dismiss)]
        if rec:
            items.append(("حذف", RED, rm))
        items.append(("حفظ", GRN, save))
        sh.buttons(items)
        sh.open()

    def budgets(self):
        saved = dict(Q("SELECT cat,lim FROM budgets WHERE del=0"))
        sh = Sheet()
        sh.box.add_widget(Txt("الميزانية الشهرية لكل فئة", 18, bold=True))
        g = GridLayout(cols=1, size_hint_y=None, spacing=dp(6))
        g.bind(minimum_height=g.setter("height"))
        fields = {}
        for c in CATS:
            r = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
            fields[c] = ArInput("بدون حد", numfilter, numeric=True, size_hint_x=.6)
            fields[c].text = str(int(saved[c])) if c in saved else ""
            r.add_widget(fields[c])
            r.add_widget(Txt(c, 14, auto=False, size_hint_x=.4))
            g.add_widget(r)
        sv = ScrollView(size_hint_y=None, height=min(Window.height * .5, dp(46 + 6) * len(CATS)))
        sv.add_widget(g)
        sh.box.add_widget(sv)

        def save():
            for c, f in fields.items():
                try:
                    v = float(f.text)
                except ValueError:
                    v = 0
                X("INSERT INTO budgets(cat,lim,del) VALUES(?,?,0) ON CONFLICT(cat) DO UPDATE SET lim=excluded.lim, del=0", (c, v)) if v > 0 else X("UPDATE budgets SET del=1 WHERE cat=?", (c,))
            sh.dismiss()
            self.refresh()
        sh.buttons([("إلغاء", GRAY, sh.dismiss), ("حفظ", GRN, save)])
        sh.open()

    # ===== المزامنة والنسخ الاحتياطي عبر Google Drive (نفس ملف وصيغة تطبيق الآيفون والحاسوب) =====
    def say(self, msg, extra=None):
        sh = Sheet()
        for k, line in enumerate(msg if isinstance(msg, list) else [msg]):
            sh.box.add_widget(Txt(line, 15 if k == 0 else 13, bold=(k == 0), color=INK if k == 0 else LBL))
            sh.box.add_widget(Widget(size_hint_y=None, height=dp(4)))
        items = [("حسناً", IND, sh.dismiss)]
        if extra:
            items.insert(0, (extra[0], GRAY, lambda: (sh.dismiss(), extra[1]())))
        sh.buttons(items)
        sh.open()

    def pick_file(self, code, name=None):
        if not ANDROID:
            return self.say("هذه الميزة تعمل على أندرويد فقط.")
        try:
            it = Intent(Intent.ACTION_CREATE_DOCUMENT if code == RC_SAVE else Intent.ACTION_OPEN_DOCUMENT)
            it.addCategory(Intent.CATEGORY_OPENABLE)
            it.setType("*/*")
            if name:
                it.putExtra(Intent.EXTRA_TITLE, name)
            it.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
            PythonActivity.mActivity.startActivityForResult(it, code)
        except Exception as e:
            self.say(str(e))

    def on_result(self, req, res, intent):
        if req not in (RC_PICK, RC_SAVE, RC_RESTORE) or res != -1 or intent is None or intent.getData() is None:
            return
        uri = intent.getData()
        us = uri.toString()
        perm_ok = True
        try:
            PythonActivity.mActivity.getContentResolver().takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        except Exception:
            perm_ok = False
        if req == RC_PICK:
            self.perm_ok = perm_ok
            open(self.cfgp, "w").write(us)
            Clock.schedule_once(lambda dt: self.sync_now(False), .2)
        else:
            Clock.schedule_once(lambda dt: self.run_bg(req, us), .2)

    def run_bg(self, req, us):
        def work():
            try:
                if req == RC_SAVE:
                    write_text(us, syncdb.export_text(self.dbp))
                    r = (True, "تم حفظ النسخة الاحتياطية بنجاح", 0)
                else:
                    n = syncdb.restore_text(self.dbp, read_text(us))
                    r = (True, f"تمت الاستعادة بنجاح ({n} سجل)", 1)
            except Exception as e:
                r = (False, f"{type(e).__name__}: {e}"[:160], 0)
            Clock.schedule_once(lambda dt: self.done(r, False))
        threading.Thread(target=work, daemon=True).start()

    def backup(self):
        self.pick_file(RC_SAVE, f"hisabati-{datetime.date.today().isoformat()}.json")

    def restore_ask(self):
        sh = Sheet()
        sh.box.add_widget(Txt("استعادة نسخة احتياطية", 18, bold=True))
        sh.box.add_widget(Txt("ستستبدل النسخة المختارة جميع البيانات الحالية. متابعة؟", 14))
        sh.buttons([("إلغاء", GRAY, sh.dismiss), ("متابعة", RED, lambda: (sh.dismiss(), self.pick_file(RC_RESTORE)))])
        sh.open()

    def sync_now(self, silent=False):
        us = open(self.cfgp).read().strip() if os.path.exists(self.cfgp) else ""
        if not us:
            return self.pick_file(RC_PICK)
        if self.syncing:
            return
        self.syncing = True
        self.sb.text = ar("جارٍ التحديث...")

        def work():
            try:
                rep = syncdb.sync_core(IO, us, self.dbp)
                r = (True, rep, rep["n_in"])
            except Exception as e:
                r = (False, f"{type(e).__name__}: {e}"[:160], 0)
            Clock.schedule_once(lambda dt: self.done(r, silent))
        threading.Thread(target=work, daemon=True).start()

    def done(self, r, silent):
        ok, msg, n = r
        self.syncing = False
        self.sb.text = ar("تحديث (Google Drive)")
        if n:
            self.refresh()
        change = ("تغيير ملف المزامنة", lambda: self.pick_file(RC_PICK))
        if ok and isinstance(msg, dict):
            lines = syncdb.report_lines(msg)
            if getattr(self, "perm_ok", True) is False:
                lines.append("تنبيه: تعذّر حفظ صلاحية الوصول الدائمة؛ قد تحتاج لاختيار الملف مجدداً بعد إغلاق التطبيق.")
            if silent and msg["verified"] and msg["drive"]:
                return
            return self.say(lines, change)
        if ok:
            return self.say(msg)
        if "SecurityException" in msg or "ermission" in msg:
            try:
                os.remove(self.cfgp)
            except OSError:
                pass
            return self.say(["انتهت صلاحية الوصول إلى الملف.", "اختر ملف المزامنة مرة أخرى من Google Drive."], ("اختيار الملف", lambda: self.pick_file(RC_PICK)))
        self.say(["فشلت العملية:", msg], change)

    # ===== الطباعة / PDF (نافذة الطباعة في أندرويد: اختر «حفظ بصيغة PDF») =====
    def report_html(self):
        m = self.ym()
        rows = lambda tb: "".join(f"<tr><td>{d}</td><td>{c}</td><td>{fmt(a)}</td><td>{n or ''}</td></tr>" for d, c, a, n in
                                  Q(f"SELECT d,{'src' if tb == 'income' else 'cat'},amount,note FROM {tb} WHERE del=0 AND substr(d,1,7)=? ORDER BY d", (m,)))
        ti = sum(r[0] for r in Q("SELECT amount FROM income WHERE del=0 AND substr(d,1,7)=?", (m,)))
        te = sum(r[0] for r in Q("SELECT amount FROM expenses WHERE del=0 AND substr(d,1,7)=?", (m,)))
        css = "body{font-family:sans-serif;margin:16px;color:#1e1b4b}table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #ddd;padding:6px;text-align:right}th{background:#1e1b4b;color:#fff}"
        head = "<tr><th>التاريخ</th><th>الفئة</th><th>المبلغ</th><th>ملاحظات</th></tr>"
        return (f"<html dir='rtl' lang='ar'><meta charset='utf-8'><style>{css}</style><h2>حساباتي - {MONTHS[self.m - 1]} {self.y}</h2>"
                f"<p>الدخل: <b>{fmt(ti)}</b> | المصروفات: <b>{fmt(te)}</b> | المتبقي: <b>{fmt(ti - te)}</b></p>"
                f"<h3>الدخل</h3><table>{head}{rows('income')}</table><h3>المصروفات</h3><table>{head}{rows('expenses')}</table></html>")

    def print_report(self):
        if not ANDROID:
            return self.say("الطباعة تعمل على أندرويد فقط.")
        try:
            holder = []

            @run_on_ui_thread
            def load():
                wv = WebView(PythonActivity.mActivity)
                holder.append(wv)
                wv.loadDataWithBaseURL(None, self.report_html(), "text/html", "UTF-8", None)

            @run_on_ui_thread
            def go():
                act = PythonActivity.mActivity
                pm = cast("android.print.PrintManager", act.getSystemService("print"))
                pm.print("hisabati", holder[0].createPrintDocumentAdapter("hisabati"), None)
            load()
            Clock.schedule_once(lambda dt: go(), 1.5)
        except Exception as e:
            self.say(f"تعذّرت الطباعة: {e}")


if __name__ == "__main__":
    AccApp().run()
