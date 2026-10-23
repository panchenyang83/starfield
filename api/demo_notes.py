"""Curated starter notes for a demo 书房 (the "narrow use case" pilot).

These are authored sample pages, not real users' data and not generated claims:
each one is a short reading note with an explicit method, so a first-time
visitor has something to actually read before deciding whether the map matters.

The HTML stays deliberately plain: it must render inside the sandboxed iframe
that 书房 books use, with no external fonts, scripts or images.
"""
from html import escape

PAPER = "#f3f0e8"
INK = "#343b3b"


def document_html(title, sections):
    """One standalone note page, styled like the in-product document view."""
    parts = []
    for heading, paragraphs in sections:
        if heading:
            parts.append("<h2>%s</h2>" % escape(heading))
        for paragraph in paragraphs:
            parts.append("<p>%s</p>" % escape(paragraph))
    body = "\n".join(parts)
    return (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>%(title)s</title><style>"
        "body{margin:0;background:%(paper)s;color:%(ink)s;"
        'font:17px/1.95 Georgia,"Microsoft YaHei",serif}'
        "article{max-width:720px;margin:0 auto;padding:56px 28px 96px}"
        "h1{font-size:28px;line-height:1.5;font-weight:500;margin:0 0 8px}"
        "h2{font-size:18px;font-weight:500;margin:34px 0 10px;letter-spacing:.02em}"
        "p{margin:0 0 12px;overflow-wrap:anywhere}"
        ".note{color:#6f7a78;font-size:14px;margin:0 0 30px}"
        "blockquote{margin:20px 0;padding:2px 0 2px 16px;border-left:2px solid #b9b3a4;color:#5a6362}"
        "</style><article><h1>%(title)s</h1>"
        '<p class="note">星屿示范书房 · 阅读笔记样例</p>%(body)s</article></html>'
    ) % {"title": escape(title), "paper": PAPER, "ink": INK, "body": body}


# (filename stem, title, sections) — sections are (heading, [paragraphs]).
NOTES = [
    (
        "读一本书之前先写下三个问题",
        "读一本书之前先写下三个问题",
        [
            ("", ["翻开第一章之前，先在纸上写三个问题：我为什么读它，我想带走什么，我可能在什么地方不同意。",
                  "问题不必漂亮。它们只有一个用处：读完之后，你能判断这次阅读有没有发生。"]),
            ("为什么不是读完再问",
             ["读完再问，问题会被书的内容塑造。你先写下的问题，才暴露你原本的处境。",
              "把问题留在同一页纸上，隔几天回看。哪些问题被回答了，哪些问题被书带偏了，一目了然。"]),
            ("一条练习",
             ["选一本正在读的书，写下三个问题，不超过三行。读完一章之后，用一句话回答其中一个，并注明它在书里的位置。"]),
        ],
    ),
    (
        "摘抄与转述要分开写",
        "摘抄与转述要分开写",
        [
            ("", ["摘抄是作者的话，转述是你自己的话。两者混在一起，过几周就分不清哪句是你想过的。",
                  "最简单的做法是左右分栏：左边原文与页码，右边用自己的话重述一遍。"]),
            ("转述要付出代价",
             ["把一段话用自己的语言写出来，必须删掉一些东西。被删掉的部分，往往正是你还没理解的地方。",
              "如果转述之后和原文几乎一样，说明这次只是抄写，还没有发生理解。"]),
            ("一条练习",
             ["挑一段两百字左右的原文，先抄写，再合上书用自己的话写三句。比较两者的差别，把差别记在旁边。"]),
        ],
    ),
    (
        "把不同意的地方标出来",
        "把不同意的地方标出来",
        [
            ("", ["同意的地方不需要笔记，不同意的地方才需要。阅读笔记的价值常常在分歧处。",
                  "标出不同意时，写清两件事：作者在什么前提下这样说，你在什么前提下不这样认为。"]),
            ("分歧不是错误",
             ["一本书的结论往往依赖它没有明说的前提。找到那个前提，比争论结论更有用。",
              "如果找不到前提，就先记下自己的困惑，不要急着给它一个判决。"]),
            ("一条练习",
             ["在最近读的一章里找一个你不同意的句子，写下它依赖的前提，再写下你的前提。两句话即可。"]),
        ],
    ),
    (
        "笔记要给未来的自己看",
        "笔记要给未来的自己看",
        [
            ("", ["写笔记时容易假设自己还记得上下文。三个月后的你不会记得，所以位置、书名、页码、当时的疑问都要写下来。",
                  "一条能用的笔记，应该让未来的你只读它就能重新进入那段阅读。"]),
            ("少写结论，多写路径",
             ["结论会过期，路径不会。记下你是怎么读到这里、在哪一页卡住、后来靠什么想通，比记下一个判断更有用。",
              "如果只剩一句结论，把它写成可以被检查的一句话。"]),
            ("一条练习",
             ["翻出三个月前的一条笔记，只看它，能不能说出当时在读什么、为什么记它。如果不能，补上缺失的位置与问题。"]),
        ],
    ),
    (
        "读完一章之后只留一句话",
        "读完一章之后只留一句话",
        [
            ("", ["每章结束，用一句话概括它改变了你什么。不是概括内容，而是概括变化。",
                  "写不出来通常不是记性不好，而是这一章还没有和已有的东西接上。"]),
            ("一句话的格式",
             ["可以借用这个句式：我以前以为……，现在我认为……，因为……。三个空都填上，才算读完。",
              "句子会随着重读改变。保留旧版本，你会看到自己的理解在移动。"]),
            ("一条练习",
             ["合上书，用上面的句式写一句，不超过四十字。第二天再读一遍，决定是否修改。"]),
        ],
    ),
]


def pages():
    """HTML pages for the seed command, in a stable order."""
    return [(stem, document_html(title, sections)) for stem, title, sections in NOTES]
