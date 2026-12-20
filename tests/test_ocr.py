from redactor.ocr import match


def test_match():
    assert match("电话 １３８-0012 3456", "phone", [])
    assert match("demo@example.org", "email", [])
    assert not match("secret", "literal", [".*"])
    assert match("测试甲乙", "literal", ["甲乙"])


def test_label_and_fragments():
    import numpy as np
    from redactor.ocr import select_lines

    def line(x, y, string):
        return (np.array([[x, y], [x + 40, y + 15]]), string, 0.95)

    label = line(0, 0, "收货人")
    beside = line(55, 0, "示例")
    below = line(0, 20, "下一行")
    far = line(0, 180, "远处")
    regions = select_lines([far, beside, below, label], "field", ["收货人"])
    assert len(regions) == 3 and all(r[0, 1] < 50 for r, s in regions)
    pieces = [line(100, 0, "3456"), line(0, 1, "138"), line(50, 2, "0012")]
    assert len(select_lines(pieces, "phone", [])) == 3
