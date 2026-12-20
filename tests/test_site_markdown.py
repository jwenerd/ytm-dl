"""Unit tests for src.site.markdown_html."""

from src.site.markdown_html import markdown_to_clean_html


class TestMarkdownToCleanHtml:
    def test_headings_paragraphs_and_hr(self) -> None:
        md = "# Title\n\nFirst line\nsecond line.\n\n---\n\n## Sub\n"
        out = markdown_to_clean_html(md)
        assert "<h1>Title</h1>" in out
        assert "<p>First line second line.</p>" in out
        assert "<hr>" in out
        assert "<h2>Sub</h2>" in out

    def test_inline_formatting_and_escaping(self) -> None:
        md = (
            "Check **bold**, *italic*, ~~old~~, `<code>`, <script>alert(1)</script>, "
            "[Safe](https://music.youtube.com/watch?v=abc), "
            "[Local](#top), [Proto](//evil.com), [Bad](javascript:alert(1))."
        )
        out = markdown_to_clean_html(md)
        assert "<strong>bold</strong>" in out
        assert "<em>italic</em>" in out
        assert "<del>old</del>" in out
        assert "<code>&lt;code&gt;</code>" in out
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out
        assert (
            'href="https://music.youtube.com/watch?v=abc" target="_blank" rel="noopener noreferrer"'
            in out
        )
        assert '<a href="#top">Local</a>' in out
        assert '<a href="#">Proto</a>' in out
        assert '<a href="#">Bad</a>' in out

    def test_lists_and_blockquotes(self) -> None:
        md = "- One\n- Two\n\n1. First\n2. Second\n\n> Quoted *note*\n"
        out = markdown_to_clean_html(md)
        assert "<ul><li>One</li><li>Two</li></ul>" in out
        assert "<ol><li>First</li><li>Second</li></ol>" in out
        assert "<blockquote><p>Quoted <em>note</em></p></blockquote>" in out

    def test_tables_with_and_without_outer_pipes(self) -> None:
        md = "| Artist | Plays |\n| --- | ---: |\n| Bonobo | 12 |\n| Plaid |\n\nA | B\n---|---\n1 | 2\n"
        out = markdown_to_clean_html(md)
        assert (
            '<div class="table-wrapper" tabindex="0" role="region" aria-label="Report table">'
            in out
        )
        assert '<th scope="col">Artist</th>' in out
        assert "<td>Bonobo</td><td>12</td>" in out
        assert "<td>Plaid</td><td></td>" in out
        assert "<td>1</td><td>2</td>" in out

    def test_fenced_code_and_mermaid(self) -> None:
        md = "```mermaid\ngraph TD\n  A-->B\n```\n\n```python\nx = 1 < 2\n```\n\n```\nraw\n"
        out = markdown_to_clean_html(md)
        assert "Chart omitted in minimal text view." in out
        assert '<pre><code class="language-python">x = 1 &lt; 2</code></pre>' in out
        assert "<pre><code>raw\n</code></pre>" in out

    def test_crlf_and_empty_input(self) -> None:
        assert markdown_to_clean_html("") == ""
        assert markdown_to_clean_html("A\r\nB") == "<p>A B</p>"
