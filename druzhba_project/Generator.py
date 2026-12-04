from DataBase import DB
from Units import Task
from Exeptions import LevelSumError
import random
import base64
import io
import os
import re
from datetime import datetime
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from PIL import Image

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt

HEADER_PX = None


class Generator():
    def __init__(self, subject: str, level_sum: int, base: DB):
        self.subject = subject
        self.level_sum = level_sum
        self.base = base
        if not ((self.subject == "MATH-OGE" and 25 <= level_sum <= 75) or (
                self.subject == "PHYS-OGE" and 22 <= level_sum <= 66)):
            raise LevelSumError

    def level_gen(self, task_am: int) -> list:
        if not (task_am <= self.level_sum <= 3 * task_am):
            raise ValueError()

        levels = []
        for i in range(task_am):
            rem = self.level_sum - sum(levels)
            k = task_am - i - 1
            lo = max(1, rem - 3 * k)
            hi = min(3, rem - k)
            levels.append(random.randint(lo, hi))
        random.shuffle(levels)

        return levels

    def _valid_protos(self, levels: list) -> list:
        first = self.base.get(task_id=None, subject_id="MATH-OGE", position_id=1,
                              topic_id="", difficulty=levels[0], type_ans=None, text=None, image=None)
        ids = {c["prototypeId"] for c in first}
        return [pid for pid in ids if all(
            self.base.get(task_id=None, subject_id="MATH-OGE", position_id=p, prototype_id=pid,
                          topic_id="", difficulty=levels[p - 1], type_ans=None, text=None, image=None)
            for p in range(1, 6))]

    def generate(self) -> list:
        if self.subject == "MATH-OGE":
            levels = None
            valid = []
            for _ in range(500):
                levels = self.level_gen(25)
                valid = self._valid_protos(levels)
                if valid:
                    break
            if not valid:
                raise ValueError("Нет общего прототипа для заданий 1-5 ни при каких сложностях")
            proto = random.choice(valid)
            tasks = []
            for position in range(1, 26):
                candidates = self.base.get(task_id=None, subject_id="MATH-OGE", position_id=position,
                                           prototype_id=proto if position <= 5 else None,
                                           topic_id="", difficulty=levels[position - 1], type_ans=None, text=None,
                                           image=None)
                if not candidates:
                    raise ValueError(f"Нет заданий для позиции {position}, сложность {levels[position - 1]}")
                rand_buf = random.choice(candidates)
                tasks.append(Task(rand_buf.get("text", ""), rand_buf.get("image", []), rand_buf.get("answer", ""),
                                  rand_buf.get("answerImages", [])))

        elif self.subject == "PHYS-OGE":
            levels = self.level_gen(22)
            tasks = []
            for position in range(1, 23):
                candidates = self.base.get(task_id=None, subject_id="PHYS-OGE", position_id=position,
                                           topic_id="", difficulty=levels[position - 1], type_ans=None, text=None,
                                           image=None)
                if not candidates:
                    raise ValueError(f"Нет заданий для позиции {position}, сложность {levels[position - 1]}")
                rand_buf = random.choice(candidates)
                tasks.append(Task(rand_buf.get("text", ""), rand_buf.get("image", []), rand_buf.get("answer", ""),
                                  rand_buf.get("answerImages", [])))
        return tasks

    def _render_latex_to_png(self, latex_text: str, fontsize=12):
        """Рендерит LaTeX в картинку и возвращает BytesIO."""
        fig = plt.figure(figsize=(0.01, 0.01))
        fig.text(0, 0, f"${latex_text}$", fontsize=fontsize, color='black')
        buf = io.BytesIO()
        fig.savefig(buf, format='png', bbox_inches='tight', pad_inches=0.05, transparent=True, dpi=300)
        plt.close(fig)
        buf.seek(0)
        return buf

    def _image_par(self, doc, img, width, max_h=None, indent=0.0, new_page=False, keep=False):
        if max_h and width * img.height / img.width > max_h:
            width = max_h * img.width / img.height
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.left_indent = Cm(-indent)
        p.paragraph_format.right_indent = Cm(-indent)
        p.paragraph_format.page_break_before = new_page
        p.paragraph_format.keep_with_next = keep
        run = p.add_run()
        run.font.size = Pt(1)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        run.add_picture(buf, width=Cm(width))

    def _header_height(self, img) -> int:
        if HEADER_PX:
            return HEADER_PX
        gray = img.convert("L")
        w, h = gray.size
        gap = max(5, int(h * 0.01))
        started = False
        blank_run = 0
        for y in range(h):
            dark = gray.crop((0, y, w, y + 1)).getextrema()[0] < 245
            if dark:
                started = True
                blank_run = 0
            elif started:
                blank_run += 1
                if blank_run >= gap:
                    return y - blank_run + 1 + gap // 2
        return int(h * 0.15)

    def _shrink_break(self, doc):
        p = doc.paragraphs[-1]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = Pt(1)
        pPr = p._p.get_or_add_pPr()
        rPr = OxmlElement('w:rPr')
        sz = OxmlElement('w:sz')
        sz.set(qn('w:val'), '2')
        rPr.append(sz)
        sect = pPr.find(qn('w:sectPr'))
        if sect is not None:
            sect.addprevious(rPr)
        else:
            pPr.append(rPr)

    def _add_formula_text(self, p, text: str):
        parts = re.split(r'(\$.*?\$)', text)
        for part in parts:
            if part.startswith('$') and part.endswith('$') and len(part) > 2:
                latex = part[1:-1]
                try:
                    img_stream = self._render_latex_to_png(latex, fontsize=12)
                    run = p.add_run()
                    run.add_picture(img_stream, height=Cm(0.55))
                except Exception:
                    p.add_run(f"[Формула: {latex}]")
            else:
                p.add_run(part)

    def _add_task(self, doc, number: int, task, answer_line: bool):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.space_after = Pt(6)
        p.paragraph_format.keep_together = True

        # картинки в задании (может быть несколько)
        pics = task.picture if isinstance(task.picture, list) else ([task.picture] if task.picture else [])
        p.paragraph_format.keep_with_next = bool(pics) or answer_line

        p.add_run(f"{number}. ").bold = True

        self._add_formula_text(p, task.text)

        for pic in pics:
            if not pic:
                continue
            try:
                img = Image.open(io.BytesIO(base64.b64decode(pic)))
                width = min(img.width / 96 * 2.54, 12)
                self._image_par(doc, img, width, max_h=8, keep=answer_line)
            except Exception:
                pass

        if answer_line:
            p = doc.add_paragraph("Ответ: " + "_" * 28 + ".")
            p.paragraph_format.space_after = Pt(8)

    def _set_header_image(self, sec, header, indent):
        sec.header.is_linked_to_previous = False
        hp = sec.header.paragraphs[0]
        hp.paragraph_format.space_after = Pt(0)
        hp.paragraph_format.left_indent = hp.paragraph_format.right_indent = Cm(-indent)
        hr = hp.add_run()
        hr.font.size = Pt(1)
        buf = io.BytesIO()
        header.save(buf, format="PNG")
        hr.add_picture(buf, width=Cm(21))

    def _add_answers(self, doc, tasks: list, prefix: str, assets_dir: str, first: bool):
        im = Image.open(os.path.join(assets_dir, f"{prefix}_answers_header.png")).convert("RGBA")
        bg = Image.new("RGBA", im.size, "white")
        bg.alpha_composite(im)
        header = bg.convert("RGB")
        header_h = 21 * header.height / header.width

        if first:
            sec = doc.sections[0]
        else:
            sec = doc.add_section(WD_SECTION.NEW_PAGE)
            self._shrink_break(doc)
        sec.page_width, sec.page_height = Cm(21), Cm(29.7)
        sec.top_margin, sec.bottom_margin = Cm(header_h + 0.3), Cm(2)
        sec.left_margin = sec.right_margin = Cm(2)
        sec.header_distance = Cm(0)
        self._set_header_image(sec, header, 2)

        def is_base64_image(s: str) -> bool:
            if not s or len(s) < 100:
                return False
            return s.startswith(("iVBOR", "/9j/", "R0lGOD", "UklGR"))

        for number, task in enumerate(tasks, start=1):
            ans = task.answer if isinstance(task.answer, str) else ""
            answer_pics = list(task.answer_images) if isinstance(task.answer_images, list) else []
            if is_base64_image(ans):
                answer_pics.insert(0, ans)
                ans = ""

            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.keep_with_next = bool(answer_pics)
            p.add_run(f"{number}. ").bold = True

            if ans:
                self._add_formula_text(p, ans)
            elif not answer_pics:
                p.add_run("не задан в базе")

            for pic in answer_pics:
                if not pic:
                    continue
                try:
                    img = Image.open(io.BytesIO(base64.b64decode(pic)))
                    width = min(img.width / 96 * 2.54, 12)
                    self._image_par(doc, img, width, max_h=8)
                except Exception:
                    pass

    def render(self, tasks: list = None, out_dir: str = "Variants", assets_dir: str = "Assets") -> str:
        if tasks is None:
            tasks = self.generate()

        if self.subject == "MATH-OGE":
            prefix, part1_end = "math", 19
            front = ["cover", "instructions", "ref_alg", "ref_pow", "ref_geo", "ref_sq"]
        else:
            prefix, part1_end = "phys", 16
            front = ["cover", "instructions", "ref_table1", "ref_table2"]

        def load(name):
            im = Image.open(os.path.join(assets_dir, f"{prefix}_{name}.png")).convert("RGBA")
            bg = Image.new("RGBA", im.size, "white")
            bg.alpha_composite(im)
            return bg.convert("RGB")

        doc = Document()
        doc.styles["Normal"].font.name = "Times New Roman"
        doc.styles["Normal"].font.size = Pt(12)

        sec = doc.sections[0]
        sec.page_width, sec.page_height = Cm(21), Cm(29.7)
        sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Cm(0)
        for i, name in enumerate(front):
            self._image_par(doc, load(name), 21, max_h=29, new_page=(i > 0))

        part1_img = load("part1")
        part2_img = load("part2")
        hpx = self._header_height(part1_img)
        header = part1_img.crop((0, 0, part1_img.width, hpx))
        header_h = 21 * header.height / header.width

        sec = doc.add_section(WD_SECTION.NEW_PAGE)
        sec.top_margin, sec.bottom_margin = Cm(header_h + 0.3), Cm(2)
        sec.left_margin = sec.right_margin = Cm(2.5)
        sec.header_distance = Cm(0)
        self._set_header_image(sec, header, 2.5)

        for number, task in enumerate(tasks, start=1):
            if number in (1, part1_end + 1):
                src = part1_img if number == 1 else part2_img
                banner = src.crop((0, hpx, src.width, src.height))
                self._image_par(doc, banner, 21, indent=2.5, new_page=(number != 1), keep=True)
            self._add_task(doc, number, task, answer_line=(number <= part1_end))

        last = doc.add_section(WD_SECTION.NEW_PAGE)
        self._shrink_break(doc)
        last.top_margin = last.bottom_margin = last.left_margin = last.right_margin = Cm(0)
        last.header_distance = Cm(0)
        last.header.is_linked_to_previous = False
        lhp = last.header.paragraphs[0]
        lhp.paragraph_format.space_after = Pt(0)
        lhp.paragraph_format.line_spacing = Pt(1)
        self._image_par(doc, load("blank"), 21, max_h=27)

        self._add_answers(doc, tasks, prefix, assets_dir, first=False)

        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"{prefix}_variant_{datetime.now():%Y%m%d_%H%M%S_%f}.docx")
        doc.save(path)
        return path

    def get_variants(self, amount: int) -> list:
        paths = []
        for n in range(1, amount + 1):
            tasks = None
            last_err = None
            for _ in range(50):
                try:
                    tasks = self.generate()
                    break
                except ValueError as e:
                    last_err = e
            if tasks is None:
                print(f"Вариант {n}: не удалось сгенерировать: {last_err}")
                continue
            try:
                path = self.render(tasks)
            except Exception as e:
                print(f"Вариант {n}: ошибка при сборке docx: {type(e).__name__}: {e}")
                continue
            print(f"Вариант {n}/{amount}: {path}")
            paths.append(path)
        return paths

    def render_answers(self, tasks: list = None, out_dir: str = "Variants", assets_dir: str = "Assets") -> str:
        if tasks is None:
            tasks = self.generate()

        prefix = "math" if self.subject == "MATH-OGE" else "phys"

        doc = Document()
        doc.styles["Normal"].font.name = "Times New Roman"
        doc.styles["Normal"].font.size = Pt(12)
        self._add_answers(doc, tasks, prefix, assets_dir, first=True)

        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"{prefix}_answers_{datetime.now():%Y%m%d_%H%M%S_%f}.docx")
        doc.save(path)
        return path