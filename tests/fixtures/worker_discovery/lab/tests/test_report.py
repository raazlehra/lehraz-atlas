from lab.api import report_endpoint
from lab.report import build_report

def test_report():
    assert report_endpoint() == build_report()
