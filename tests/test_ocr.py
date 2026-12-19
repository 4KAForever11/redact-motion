from redactor.ocr import match


def test_match():
    assert match("电话 １３８-0012 3456", "phone", [])
    assert match("demo@example.org", "email", [])
    assert not match("secret", "literal", [".*"])
    assert match("测试甲乙", "literal", ["甲乙"])
