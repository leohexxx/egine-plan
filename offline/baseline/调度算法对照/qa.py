"""Run tests in the current tree and write the result only on explicit request."""
import baseline
import boot
import unittest,io,sys
if __name__=="__main__":
    buf=io.StringIO()
    checks=unittest.defaultTestLoader.discover(str(boot.ROOT),pattern="test_*.py")
    result=unittest.TextTestRunner(stream=buf,verbosity=2).run(checks)
    print(buf.getvalue())
    if not result.wasSuccessful() or result.skipped or not result.testsRun:
        raise SystemExit(1)
    if "--log" in sys.argv:
        (boot.ROOT/"测试记录.txt").write_text(buf.getvalue(),encoding="utf-8")
