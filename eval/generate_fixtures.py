"""Generate deterministic test fixtures: real PNG diagrams, real PDF/PPTX KB docs, and simulated Chaoxing HTML pages."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches


def _load_font(size: int = 20) -> ImageFont.ImageFont:
    for path in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ):
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def generate_circuit_images(images_dir: Path) -> None:
    images_dir.mkdir(parents=True, exist_ok=True)
    font_lg = _load_font(22)
    font_md = _load_font(18)

    # 1. RC Low-Pass Filter diagram: R = 1 kOhm, C = 1/(2*pi) uF -> fc = 1/(2*pi*R*C) = 1000 Hz = 1 kHz
    img = Image.new("RGB", (640, 320), "white")
    d = ImageDraw.Draw(img)
    d.text((20, 15), "RC Low-Pass Filter Circuit", fill="black", font=font_lg)
    # Input terminal
    d.text((30, 125), "Vin", fill="blue", font=font_md)
    d.line([(75, 135), (160, 135)], fill="black", width=3)
    # Resistor box
    d.rectangle([(160, 115), (290, 155)], outline="black", width=3)
    d.text((178, 125), "R = 1 kOhm", fill="black", font=font_md)
    # Wire to output node
    d.line([(290, 135), (480, 135)], fill="black", width=3)
    d.text((495, 125), "Vout", fill="red", font=font_md)
    # Capacitor branch
    d.line([(380, 135), (380, 185)], fill="black", width=3)
    d.line([(345, 185), (415, 185)], fill="black", width=4)
    d.line([(345, 205), (415, 205)], fill="black", width=4)
    d.line([(380, 205), (380, 260)], fill="black", width=3)
    d.text((425, 182), "C = 1/(2*pi) uF", fill="black", font=font_md)
    # Ground rail
    d.line([(75, 260), (480, 260)], fill="black", width=3)
    d.text((355, 272), "GND", fill="black", font=font_md)
    img.save(images_dir / "rc_lowpass.png")

    # 2. AM Modulation Spectrum diagram: fc = 100 kHz, LSB = 95 kHz, USB = 105 kHz -> BW = 10 kHz, fm = 5 kHz
    img2 = Image.new("RGB", (640, 320), "white")
    d2 = ImageDraw.Draw(img2)
    d2.text((20, 15), "Standard AM Signal Spectrum |S(f)|", fill="black", font=font_lg)
    # Axes
    d2.line([(60, 240), (580, 240)], fill="black", width=3)
    d2.line([(80, 60), (80, 250)], fill="black", width=3)
    d2.text((545, 250), "f (kHz)", fill="black", font=font_md)
    # Impulses at 95, 100, 105 kHz
    # 95 kHz (LSB)
    d2.line([(240, 240), (240, 150)], fill="blue", width=4)
    d2.text((215, 250), "95 kHz", fill="blue", font=font_md)
    d2.text((215, 125), "LSB", fill="blue", font=font_md)
    # 100 kHz (Carrier)
    d2.line([(340, 240), (340, 80)], fill="red", width=5)
    d2.text((310, 250), "100 kHz", fill="red", font=font_md)
    d2.text((310, 55), "Carrier fc", fill="red", font=font_md)
    # 105 kHz (USB)
    d2.line([(440, 240), (440, 150)], fill="blue", width=4)
    d2.text((412, 250), "105 kHz", fill="blue", font=font_md)
    d2.text((415, 125), "USB", fill="blue", font=font_md)
    img2.save(images_dir / "am_spectrum.png")


def generate_kb_docs(kb_dir: Path) -> None:
    kb_dir.mkdir(parents=True, exist_ok=True)

    # 1. Markdown textbook notes (通信原理核心笔记)
    (kb_dir / "comm_principles_notes.md").write_text(
        """# 通信原理核心复习笔记（通信工程专业）

## 1. 信息论与信道容量（香农公式）
连续高斯白噪声（AWGN）信道容量由香农公式给出：
$C = B \\log_2(1 + S/N)$
其中 $B$ 为信道带宽（Hz），$S/N$ 为线性信噪比（功率比）。
注意分贝换算：$\\text{SNR}_{\\text{dB}} = 10 \\log_{10}(S/N)$。
例如：当 $B = 3\\text{ kHz}$、$\\text{SNR} = 30\\text{ dB}$ 时，$S/N = 10^3 = 1000$，因此 $C = 3000 \\times \\log_2(1001) \\approx 29.90\\text{ kbps}$。
当 $B = 4\\text{ kHz}$、$S/N = 15$ 时，$C = 4000 \\times \\log_2(16) = 16\\text{ kbps}$。
香农极限：即使带宽 $B \\to \\infty$，在给定信号功率 $S$ 和噪声功率谱密度 $n_0$ 时，信道容量趋于极限值 $C_\\infty = 1.44 S / n_0$，并不会趋于无穷大。

## 2. 采样定理与 PCM 编码
低通采样定理（奈奎斯特采样定理）：若模拟信号最高频率为 $f_H$，则无失真恢复原信号所需的最小采样频率（奈奎斯特速率）为 $f_s = 2 f_H$。
脉冲编码调制（PCM）的三个基本步骤依次是：抽样（采样）、量化、编码。
PCM 比特率计算：$R_b = f_s \\times N$，其中 $N = \\log_2(L)$ 为每样值编码位数，$L$ 为量化电平数。
例如：语音信号带宽 $4\\text{ kHz}$，按奈奎斯特速率 $f_s = 8\\text{ kHz}$ 采样，采用 256 级量化（$N=8\\text{ bit}$），则 PCM 速率为 $8\\text{ kHz} \\times 8\\text{ bit} = 64\\text{ kbps}$。

## 3. 模拟调制（AM / DSB / SSB / FM）
- 标准调幅（AM）信号带宽为调制信号最高频率的 2 倍：$B_{\\text{AM}} = 2 f_m$。
- 双边带抑制载波（DSB-SC）信号带宽同样为 $2 f_m$，但功率利用率高于标准 AM，需要相干解调。
- 单边带（SSB）信号带宽为 $f_m$，频谱利用率最高。
- 调频（FM）带宽由卡森公式近似给出：$B_{\\text{FM}} = 2(\\Delta f + f_m) = 2(m_f + 1) f_m$。
- 相干解调适用于 AM、DSB、SSB 信号；包络检波仅适用于常规 AM（且调制深度 $m_a \\le 1$）信号，不适用于 DSB-SC。

## 4. 数字基带与频带传输
- 无码间串扰（ISI）的奈奎斯特第一准则：在基带带宽 $B$ 内，理想低通系统的最高码元传输速率（奈奎斯特速率）为 $R_B = 2B$ Baud，最大频带利用率为 $2\\text{ Baud/Hz}$。
- 升余弦滚降滤波器（滚降系数 $\\alpha \\in [0, 1]$）的带宽为 $B = (1 + \\alpha) R_B / 2$，当 $\\alpha = 0.5$、$R_B = 2000\\text{ Baud}$ 时，$B = 1500\\text{ Hz}$。
- 常见二进制数字调制方式抗噪声性能（相同信噪比下相干解调）：2PSK > 2FSK > 2ASK。
- QPSK（四相相移键控）每个码元携带 2 bit 信息，因此在相同比特速率下，其码元速率为 2PSK 的一半。

## 5. 差错控制编码与滤波器
- 线性分组码最小汉明距离 $d_{\\min}$：
  - 仅检错能力：$e_d = d_{\\min} - 1$
  - 仅纠错能力：$e_c = \\lfloor (d_{\\min} - 1) / 2 \\rfloor$
  - 例如 $d_{\\min} = 5$ 时，最多可检测 4 位错误，或纠正 2 位错误。
- 一阶 RC 低通滤波器的 -3 dB 截止频率为 $f_c = \\frac{1}{2\\pi R C}$。
""",
        encoding="utf-8",
    )

    # 2. Real PPTX slide deck (数字通信重点.pptx)
    prs = Presentation()
    slide1 = prs.slides.add_slide(prs.slide_layouts[1])
    slide1.shapes.title.text = "第5章 数字调制与复用技术"
    slide1.placeholders[1].text = (
        "1. 多路复用技术包括：频分复用(FDM)、时分复用(TDM)、码分复用(CDM)、正交频分复用(OFDM)。\n"
        "2. OFDM 通过子载波正交重叠大幅提高频谱利用率，并通过循环前缀(CP)对抗多径引起的码间串扰(ISI)。\n"
        "3. 匹配滤波器在抽样时刻使输出信噪比达到最大，其冲激响应为 h(t) = k * s(T - t)。"
    )
    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "第6章 噪声与链路预算"
    slide2.placeholders[1].text = (
        "1. 功率比 2 倍约等于 3 dB，10 倍等于 10 dB，100 倍等于 20 dB。\n"
        "2. dBm 是以 1 mW 为基准的绝对功率电平：P(dBm) = 10 log10(P / 1mW)，例如 1 W = 30 dBm。\n"
        "3. 热噪声功率 N = kTB，与带宽 B 成正比。"
    )
    prs.save(str(kb_dir / "digital_comm_slides.pptx"))

    # 3. Minimal valid PDF (using raw PDF structure — zero external PDF writer needed, verified readable by pypdf!)
    _write_simple_pdf(
        kb_dir / "channel_coding_summary.pdf",
        [
            "Channel Coding Summary for Communication Engineering",
            "Hamming code (7,4) has n=7, k=4, d_min=3, can correct 1-bit error.",
            "Cyclic Redundancy Check (CRC) is widely used for error detection in data link layer.",
            "Shannon capacity C = B * log2(1 + S/N). For B=4kHz, S/N=15, C=16kbps.",
        ],
    )


def _write_simple_pdf(out_path: Path, lines: list[str]) -> None:
    """Create a valid minimal PDF readable by pypdf."""
    escaped = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
    stream_cmds = ["BT", "/F1 12 Tf", "50 750 Td", "18 TL"]
    for idx, line in enumerate(escaped):
        if idx == 0:
            stream_cmds.append(f"({line}) Tj")
        else:
            stream_cmds.append(f"T* ({line}) Tj")
    stream_cmds.append("ET")
    stream = "\n".join(stream_cmds).encode("latin-1")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    out_path.write_bytes(bytes(pdf))


def generate_mock_htmls(fixtures_dir: Path) -> None:
    fixtures_dir.mkdir(parents=True, exist_ok=True)

    practice_html = r"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>通信原理第3章随堂练习 - 学习通模拟页</title></head>
<body>
  <h1 class="courseName">通信原理（通信工程专业）</h1>

  <!-- Q1: Single choice (classic .questionLi with answertype=0) -->
  <div class="questionLi" data="eval_q01" typename="单选题">
    <input type="hidden" name="answertype_1" value="0" />
    <h3 class="mark_name">1. <span class="colorShallow">(单选题)</span> 脉冲编码调制（PCM）的三个基本步骤按先后顺序依次为（ ）。</h3>
    <ul class="mark_letter">
      <li>A. 抽样、量化、编码</li>
      <li>B. 量化、抽样、编码</li>
      <li>C. 编码、抽样、量化</li>
      <li>D. 滤波、调制、解调</li>
    </ul>
  </div>

  <!-- Q2: Single choice (binary modulation comparison) -->
  <div class="questionLi" data="eval_q02" typename="单选题">
    <h3 class="mark_name">2. 【单选题】在相同信噪比和相干解调条件下，以下二进制数字调制方式中抗噪声性能最好的是：</h3>
    <ul class="mark_letter">
      <li>A、2ASK</li>
      <li>B、2FSK</li>
      <li>C、2PSK</li>
      <li>D、OOK</li>
    </ul>
  </div>

  <!-- Q3: Multiple choice (with Chaoxing stem_answer style) -->
  <div class="questionLi" data="eval_q03" typename="多选题">
    <input type="hidden" name="answertype_3" value="1" />
    <div class="Zy_TItle"><div class="clearfix">3. （多选题）以下哪些调制方式可以采用相干解调正确恢复基带信号？</div></div>
    <div class="stem_answer">
      <div class="answer_p">A. 标准调幅（AM）</div>
      <div class="answer_p">B. 双边带抑制载波（DSB-SC）</div>
      <div class="answer_p">C. 单边带（SSB）</div>
      <div class="answer_p">D. 仅包络检波专用码</div>
    </div>
  </div>

  <!-- Q4: Multiple choice (OFDM & multiplexing) -->
  <div class="questionLi" data="eval_q04" typename="多选题">
    <h3 class="mark_name">4. (多选题) 关于正交频分复用（OFDM）技术，下列说法正确的有（ ）。</h3>
    <ul class="mark_letter">
      <li>A. 各子载波频谱相互正交重叠，频谱利用率高</li>
      <li>B. 通过引入循环前缀（CP）有效对抗多径引起的码间串扰（ISI）</li>
      <li>C. 峰均功率比（PAPR）始终等于 1</li>
      <li>D. 可利用 IFFT/FFT 高效实现调制与解调</li>
    </ul>
  </div>

  <!-- Q5: Judgement (True) -->
  <div class="questionLi" data="eval_q05" typename="判断题">
    <input type="hidden" name="answertype_5" value="3" />
    <h3 class="mark_name">5. (判断题) 对于双边带抑制载波（DSB-SC）信号，不能直接使用简单包络检波器无失真地解调。</h3>
    <ul class="mark_letter">
      <li>A. 正确</li>
      <li>B. 错误</li>
    </ul>
  </div>

  <!-- Q6: Judgement (False - Shannon infinite bandwidth trap!) -->
  <div class="questionLi" data="eval_q06" typename="判断题">
    <h3 class="mark_name">6. 【判断题】在信号功率与高斯白噪声功率谱密度固定不变的情况下，只要无限增大信道带宽 B，香农信道容量 C 就可以趋于无穷大。</h3>
    <ul class="mark_letter">
      <li>A. 对</li>
      <li>B. 错</li>
    </ul>
  </div>

  <!-- Q7: Completion (Fill-in-the-blank, single blank) -->
  <div class="questionLi" data="eval_q07" typename="填空题">
    <input type="hidden" name="answertype_7" value="2" />
    <h3 class="mark_name">7. (填空题) 若语音模拟信号的最高频率为 4 kHz，按奈奎斯特采样定理采样并采用 256 级量化，则生成的 PCM 信号比特率为 ______ kbps。</h3>
  </div>

  <!-- Q8: Completion (Multi-blank with Hamming distance) -->
  <div class="questionLi" data="eval_q08" typename="填空题">
    <h3 class="mark_name">8. (填空题) 某线性分组码的最小汉明距离为 5，则该码仅用于检错时最多可检测 ____ 位错，仅用于纠错时最多可纠正 ____ 位错。（用#分隔两个数字）</h3>
  </div>

  <!-- Q9: Math calculation with MathJax LaTeX formula -->
  <div class="questionLi" data="eval_q09" typename="计算题">
    <h3 class="mark_name">9. 【计算题】已知某 AWGN 信道带宽 <script type="math/tex">B = 4\text{ kHz}</script><span class="MathJax_Preview">B=4kHz</span>，线性信噪比 <script type="math/tex">S/N = 15</script>，根据香农公式 <script type="math/tex">C = B\log_2(1 + S/N)</script>，求该信道的容量（单位：kbps）。</h3>
  </div>

  <!-- Q10: Math calculation with KaTeX formula (Raised Cosine bandwidth) -->
  <div class="questionLi" data="eval_q10" typename="计算题">
    <h3 class="mark_name">10. (计算题) 某基带传输系统采用升余弦滚降滤波器，滚降系数
      <span class="katex"><annotation encoding="application/x-tex">\alpha = 0.5</annotation></span>，
      码元传输速率 <span data-latex="R_B = 2000\text{ Baud}">RB=2000 Baud</span>，
      求系统所需的最小传输带宽（单位：Hz）。</h3>
  </div>

  <!-- Q11: Multimodal image + formula (RC Low-Pass Filter PNG) -->
  <div class="questionLi" data="eval_q11" typename="单选题">
    <h3 class="mark_name">11. (单选题) 观察下图所示的一阶 RC 低通滤波器电路，利用截止频率公式 <img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7" data-latex="f_c = \frac{1}{2\pi R C}" alt="fc=1/(2piRC)" />，计算该电路的 -3 dB 截止频率为（ ）。
      <br><img src="images/rc_lowpass.png" alt="RC低通滤波器电路图" />
    </h3>
    <ul class="mark_letter">
      <li>A. 100 Hz</li>
      <li>B. 1 kHz</li>
      <li>C. 10 kHz</li>
      <li>D. 6.28 kHz</li>
    </ul>
  </div>

  <!-- Q12: Multimodal image (AM Spectrum PNG) -->
  <div class="questionLi" data="eval_q12" typename="单选题">
    <h3 class="mark_name">12. (单选题) 下图为某标准调幅（AM）信号的频谱图，根据图中标注的载波与边带频率，该 AM 信号的传输带宽为（ ）。
      <br><img src="images/am_spectrum.png" alt="AM信号频谱图" />
    </h3>
    <ul class="mark_letter">
      <li>A. 5 kHz</li>
      <li>B. 10 kHz</li>
      <li>C. 100 kHz</li>
      <li>D. 200 kHz</li>
    </ul>
  </div>

  <!-- Q13: Duplicate of Q1 with different numbering, fullwidth punctuation, and extra spaces -->
  <div class="questionLi" data="eval_q13_dup" typename="单选题">
    <h3 class="mark_name">99、 （单选题）  脉冲编码调制 (PCM) 的三个基本步骤按先后顺序依次为 ( ) 。</h3>
    <ul class="mark_letter">
      <li>A. 滤波、调制、解调</li>
      <li>B. 抽样、量化、编码</li>
      <li>C. 编码、抽样、量化</li>
      <li>D. 量化、抽样、编码</li>
    </ul>
  </div>

  <!-- Q14: Incomplete question (missing options for a single-choice question!) -->
  <div class="questionLi" data="eval_q14_incomplete" typename="单选题">
    <h3 class="mark_name">14. (单选题) 下列关于匹配滤波器的描述中，错误的是（ ）。</h3>
    <ul class="mark_letter"></ul>
  </div>

  <!-- Q15: Incomplete question (broken image + near-empty stem) -->
  <div class="questionLi" data="eval_q15_broken" typename="单选题">
    <h3 class="mark_name">15. <img src="broken://missing_diagram.png" alt="" /></h3>
    <ul class="mark_letter">
      <li>A. 选项1</li>
      <li>B. 选项2</li>
    </ul>
  </div>
</body>
</html>
"""
    (fixtures_dir / "mock_chaoxing_practice.html").write_text(practice_html, encoding="utf-8")

    # Shuffled-options page (same questions Q1-Q6, Q11, Q12 with shuffled option order + spacing tweaks)
    shuffled_html = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>通信原理第3章复测（乱序选项模拟）</title></head>
<body>
  <h1 class="courseName">通信原理（通信工程专业）</h1>

  <div class="TiMu newTiMu" data="shuf_q01" typename="单选题">
    <div class="Zy_TItle"><div class="clearfix">1. 脉冲编码调制（PCM）的三个基本步骤按先后顺序依次为（ ）。</div></div>
    <ul class="Zy_ulTop">
      <li>A. 滤波、调制、解调</li>
      <li>B. 编码、抽样、量化</li>
      <li>C. 抽样、量化、编码</li>
      <li>D. 量化、抽样、编码</li>
    </ul>
  </div>

  <div class="TiMu newTiMu" data="shuf_q02" typename="单选题">
    <div class="Zy_TItle"><div class="clearfix">2. 在相同信噪比和相干解调条件下，以下二进制数字调制方式中抗噪声性能最好的是：</div></div>
    <ul class="Zy_ulTop">
      <li>A. 2PSK</li>
      <li>B. OOK</li>
      <li>C. 2ASK</li>
      <li>D. 2FSK</li>
    </ul>
  </div>

  <div class="TiMu newTiMu" data="shuf_q03" typename="多选题">
    <div class="Zy_TItle"><div class="clearfix">3. 以下哪些调制方式可以采用相干解调正确恢复基带信号？</div></div>
    <ul class="Zy_ulTop">
      <li>A. 仅包络检波专用码</li>
      <li>B. 单边带（SSB）</li>
      <li>C. 标准调幅（AM）</li>
      <li>D. 双边带抑制载波（DSB-SC）</li>
    </ul>
  </div>

  <div class="TiMu newTiMu" data="shuf_q05" typename="判断题">
    <div class="Zy_TItle"><div class="clearfix">4. 对于双边带抑制载波（DSB-SC）信号，不能直接使用简单包络检波器无失真地解调。</div></div>
    <ul class="Zy_ulTop">
      <li>A. 错误</li>
      <li>B. 正确</li>
    </ul>
  </div>
</body>
</html>
"""
    (fixtures_dir / "mock_chaoxing_shuffled.html").write_text(shuffled_html, encoding="utf-8")


def main() -> None:
    fixtures_dir = Path(__file__).resolve().parent / "fixtures"
    generate_circuit_images(fixtures_dir / "images")
    generate_kb_docs(fixtures_dir / "kb_docs")
    generate_mock_htmls(fixtures_dir)
    print(f"Generated eval fixtures in {fixtures_dir}")


if __name__ == "__main__":
    main()
