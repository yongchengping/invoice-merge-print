"""主窗口的 ttk 主题和矢量小图标。仅影响屏幕显示，不参与 PDF 渲染与打印。"""
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

BG = '#f2f5fa'
CARD = '#ffffff'
INK = '#16263e'
MUTED = '#536680'
SUBTLE = '#687b94'
BLUE = '#2463eb'
BLUE_DARK = '#194ec7'
BLUE_SOFT = '#e9f1ff'
RED = '#c03946'
RED_SOFT = '#fff0f2'
AMBER = '#ad590e'
AMBER_SOFT = '#fff7e8'
GREEN = '#087e62'
BORDER = '#dce4ef'
STAGE = '#e9eef6'

# 通过 24×24 网格绘制图形，避免依赖某一版本的 Windows 图标字体。
STROKES = {
    'plus': [(5,12,19,12), (12,5,12,19)],
    'folder': [(2,7,2,5,9,5,11,7,21,7,21,10), (2,7,2,19,19,19,22,10,6,10,2,19)],
    'export': [(12,2,12,15), (7,10,12,15,17,10), (4,14,4,20,20,20,20,14)],
    'print': [(6,8,6,3,18,3,18,8), (6,17,2,17,2,8,22,8,22,17,18,17),
              (6,13,18,13,18,21,6,21,6,13), (17,10.5,18,10.5)],
    'shield': [(12,2,21,6,20,14,17,18,12,22,7,18,4,14,3,6,12,2), (8,12,11,15,16,9)],
    'globe': [(3,12,21,12), (12,2,9,6,8,12,9,18,12,22,15,18,16,12,15,6,12,2)],
    'info': [(12,7,12,7.5), (11,11,12,11,12,17), (10,17,14,17)],
    'vertical': [(4,12,20,12)], 'horizontal': [(12,3,12,21)], 'single': [],
    'up': [(5,10,12,3,19,10), (12,3,12,21)], 'down': [(5,14,12,21,19,14), (12,21,12,3)],
    'trash': [(3,6,21,6), (9,6,9,3,15,3,15,6), (5,6,6,21,18,21,19,6), (10,10,10,17), (14,10,14,17)],
    'remove': [(5,12,19,12)],
    'refresh': [(15,8,20,8,20,3), (9,16,4,16,4,21)],
    'cash': [(7,6,12,12,17,6), (12,12,12,18), (8,12,16,12), (8,15,16,15)],
    'list': [(7,7,17,7), (7,11,17,11), (7,15,13,15)],
    'paper': [(5,2,14,2,20,8,20,22,5,22,5,2), (14,2,14,8,20,8), (9,13,16,13), (9,17,14,17)],
    'copy': [(8,5,8,2,21,2,21,16,18,16), (3,8,15,8,15,21,3,21,3,8)],
    'check': [(5,12,10,17,19,7)],
    'fit': [(3,9,3,3,9,3), (15,3,21,3,21,9), (3,15,3,21,9,21), (15,21,21,21,21,15)],
}


def symbol(name, color, size, tile=None):
    image = Image.new('RGBA', (144, 144))
    pen = ImageDraw.Draw(image)
    if tile:
        pen.rounded_rectangle((0, 0, 143, 143), radius=38, fill=tile)
        image.alpha_composite(symbol(name, color, 81), (31, 31))
    else:
        for points in STROKES[name]:
            pen.line([round(x * 6) for x in points], fill=color, width=11, joint='curve')
        if name in ('globe', 'info', 'cash'):
            pen.ellipse((10, 10, 134, 134), outline=color, width=11)
        if name in ('vertical', 'horizontal', 'single', 'list'):
            pen.rounded_rectangle((19, 9, 125, 135), radius=12, outline=color, width=11)
        if name == 'refresh':
            for start in (28, 208):
                pen.arc((16, 16, 128, 128), start, start + 128, fill=color, width=11)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def empty_art():
    """一叠带有印章的票据。"""
    image = Image.new('RGBA', (600, 400))
    pen = ImageDraw.Draw(image)
    pen.ellipse((70, 42, 536, 374), fill='#f1f6ff')
    pen.ellipse((102, 331, 492, 369), fill='#dfebff')
    for x, y, r in [(65, 164, 13), (507, 67, 15), (547, 205, 8), (115, 295, 7)]:
        pen.polygon([(x-r,y), (x-3,y-3), (x,y-r), (x+3,y-3), (x+r,y),
                     (x+3,y+3), (x,y+r), (x-3,y+3)], fill='#81abff')
    sheet = Image.new('RGBA', image.size)
    ImageDraw.Draw(sheet).rounded_rectangle((151, 84, 388, 323), radius=24, fill='#abcaff')
    image.alpha_composite(sheet.rotate(13, resample=Image.Resampling.BICUBIC))
    pen.rounded_rectangle((194, 36, 432, 331), radius=24, fill=CARD, outline='#79a8fc', width=7)
    for y, length, color in [(78, 90, BLUE), (129, 153, '#acc9ff'), (166, 124, '#acc9ff'),
                             (203, 152, '#acc9ff'), (257, 76, '#558efa')]:
        pen.rounded_rectangle((230, y, 230 + length, y + 14), radius=7, fill=color)
    pen.ellipse((345, 220, 476, 351), fill=BLUE, outline=CARD, width=8)
    image.alpha_composite(symbol('check', CARD, 80), (370, 245))
    return image.resize((156, 104), Image.Resampling.LANCZOS)


class Theme:
    """图像生命周期跟随 Tk 根窗口，多次刷新表格时不重复创建。"""
    def __init__(self, root, family):
        self.root = root
        self._images = {}
        self.style = style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('.', font=(family, -13), background=BG, foreground=INK)
        style.configure('Card.TFrame', background=CARD)
        style.configure('Card.TLabel', background=CARD, foreground=INK)
        style.configure('Muted.Card.TLabel', foreground=MUTED)
        style.configure('TSeparator', background=BORDER)
        style.configure('Sash', sashthickness=12, gripcount=0, sashrelief='flat', background=BG)
        style.configure('Treeview', background=CARD, fieldbackground=CARD, borderwidth=0,
                        rowheight=40, foreground=INK, font=(family, -13))
        style.layout('Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
        style.configure('Treeview.Heading', background='#f3f6fb', foreground=MUTED,
                        font=(family, -12, 'bold'), relief='flat', borderwidth=0, padding=(3, 9))
        style.layout('Treeview.Heading', [('Treeheading.cell', {'sticky': 'nsew'}),
                     ('Treeheading.padding', {'sticky': 'nsew', 'children': [
                         ('Treeheading.text', {'sticky': 'we'})]})])
        style.map('Treeview.Heading', background=[('active', '#e9eff9')])
        style.map('Treeview', background=[('selected', '#e6efff')], foreground=[('selected', BLUE_DARK)])
        for name in ('Vertical.TScrollbar', 'Horizontal.TScrollbar'):
            style.configure(name, background='#d2dceb', troughcolor=CARD, arrowsize=11,
                            bordercolor=CARD, lightcolor='#d2dceb', darkcolor='#d2dceb', borderwidth=0)
        for name in ('TSpinbox', 'TCombobox'):
            style.configure(name, background=CARD, fieldbackground=CARD, arrowcolor=MUTED,
                            arrowsize=12, padding=(6, 5), bordercolor='#cfd9e8',
                            lightcolor=CARD, darkcolor=CARD, relief='flat')
            style.map(name, fieldbackground=[('disabled', BG), ('readonly', CARD)],
                      foreground=[('disabled', SUBTLE), ('readonly', INK)],
                      selectbackground=[('readonly', CARD)], selectforeground=[('readonly', INK)],
                      bordercolor=[('focus', BLUE), ('active', '#9fb7da')])
        style.configure('Card.TCheckbutton', background=CARD, foreground=INK,
                        font=(family, -13), padding=2)
        style.map('Card.TCheckbutton', background=[('active', CARD)],
                  foreground=[('disabled', SUBTLE), ('active', BLUE)])
        self._init_checks()
        self._init_buttons(family)
        self._init_tabs(family)

    def image(self, key, image):
        photo = ImageTk.PhotoImage(image, master=self.root)
        self._images[key] = photo
        return photo

    def icon(self, name, color=MUTED, size=17, tile=None):
        key = name, color, size, tile
        return self._images.get(key) or self.image(key, symbol(*key))

    def _box(self, fill, outline, size=24, radius=7, tick=False):
        key = fill, outline, size, radius, tick
        if key not in self._images:
            pixels = size * 4
            image = Image.new('RGBA', (pixels, pixels))
            ImageDraw.Draw(image).rounded_rectangle((0, 0, pixels-1, pixels-1), radius=radius*4,
                                                     fill=fill, outline=outline, width=4)
            if tick:
                image.alpha_composite(symbol('check', CARD, pixels))
            self.image(key, image.resize((size, size), Image.Resampling.LANCZOS))
        return self._images[key]

    def _init_checks(self):
        style = self.style
        style.element_create('Invoice.check', 'image', self._box(CARD, '#a5b4c9', 16, 4),
                             ('disabled', 'selected', self._box('#b0bfd6', None, 16, 4, True)),
                             ('selected', self._box(BLUE, None, 16, 4, True)),
                             ('active', self._box(BLUE_SOFT, BLUE, 16, 4)), width=21, sticky='w')
        style.layout('Card.TCheckbutton', [('Checkbutton.padding', {'children': [
            ('Invoice.check', {'side': 'left'}), ('Checkbutton.focus', {'children': [
                ('Checkbutton.label', {'sticky': 'nswe'})]})]})])

    def _init_buttons(self, family):
        for name, normal, edge, hover, text, pad in (
            ('TButton', CARD, '#cdd9eb', '#f0f5ff', INK, (14, 8)),
            ('Accent.TButton', BLUE, BLUE, BLUE_DARK, CARD, (17, 8)),
            ('Ghost.TButton', CARD, None, '#eef4ff', MUTED, (7, 6)),
            ('Danger.TButton', CARD, None, RED_SOFT, RED, (7, 6)),
            ('Layout.TRadiobutton', '#f3f6fa', None, '#eaf0fa', MUTED, (10, 7)),
        ):
            element = 'Surface.' + name
            self.style.element_create(element, 'image', self._box(normal, edge),
                ('disabled', self._box(CARD if edge is None else '#f1f5fa', None)),
                ('selected', self._box(BLUE_SOFT, '#adcaff')),
                ('pressed', self._box(hover, edge)), ('focus', self._box(normal, '#8cb3fc')),
                ('active', self._box(hover, edge)), border=8, padding=0, sticky='nswe')
            self.style.layout(name, [(element, {'sticky': 'nsew', 'children': [
                ('Button.padding', {'sticky': 'nsew', 'children': [
                    ('Button.label', {'sticky': 'nswe'})]})]})])
            self.style.configure(name, background=CARD, anchor='center', width=0, padding=pad,
                                 foreground=text, font=(family, -13, 'bold' if text == CARD else 'normal'))
            self.style.map(name, background=[('disabled', CARD), ('active', CARD)], foreground=[('disabled', '#95a4bb'), ('selected', BLUE_DARK)])

    def _init_tabs(self, family):
        def tab_image(fill, edge):
            image = Image.new('RGB', (8, 8), fill)
            ImageDraw.Draw(image).rectangle((0, 5 if edge == BLUE else 7, 7, 7), fill=edge)
            return self.image(('tab', fill, edge), image)
        style = self.style
        style.configure('TNotebook', background=CARD, borderwidth=0, tabmargins=0, tabposition='nw')
        style.element_create('Invoice.client', 'image', tab_image(CARD, CARD), border=0, padding=0, sticky='nsew')
        style.layout('TNotebook', [('Invoice.client', {'sticky': 'nsew'})])
        style.element_create('Invoice.tab', 'image', tab_image(CARD, BORDER),
                             ('selected', tab_image(CARD, BLUE)), ('active', tab_image('#f5f8ff', BORDER)),
                             border=3, padding=0, sticky='nsew')
        style.layout('TNotebook.Tab', [('Invoice.tab', {'sticky': 'nsew', 'children': [
            ('Notebook.padding', {'sticky': 'nsew', 'children': [
                ('Notebook.label', {'sticky': 'nsew'})]})]})])
        style.configure('TNotebook.Tab', padding=(14, 13), font=(family, -13, 'bold'), foreground=MUTED)
        style.map('TNotebook.Tab', foreground=[('selected', BLUE), ('active', BLUE_DARK)],
                  padding=[('selected', (14, 13)), ('!selected', (14, 13))], expand=[('selected', (0, 0, 0, 0))])
