"""Export a Word / PowerPoint / Excel file to PDF with the installed Office.

Run as a separate process via "main.py --office-pdf" (see core.converters._office_to_pdf) so a stuck
Office instance can be timed out without freezing the app.
usage: main.py --office-pdf <docx|pptx|sheet> <src> <out.pdf>
"""
import sys

import pythoncom
import win32com.client


def main(kind, src, out):
    pythoncom.CoInitialize()
    if kind == "docx":
        app = win32com.client.DispatchEx("Word.Application")
        app.Visible = False
        app.DisplayAlerts = 0
        try:
            d = app.Documents.Open(src, False, True, False)   # FileName, ConfirmConversions, ReadOnly, AddToRecentFiles
            d.ExportAsFixedFormat(out, 17)                    # wdExportFormatPDF
            d.Close(0)
        finally:
            app.Quit()
    elif kind == "pptx":
        app = win32com.client.DispatchEx("PowerPoint.Application")
        try:
            p = app.Presentations.Open(src, True, False, False)  # FileName, ReadOnly, Untitled, WithWindow
            p.SaveAs(out, 32)                                   # ppSaveAsPDF
            p.Close()
        finally:
            if app.Presentations.Count == 0:
                app.Quit()
    elif kind == "sheet":
        app = win32com.client.DispatchEx("Excel.Application")
        app.Visible = False
        app.DisplayAlerts = False
        try:
            wb = app.Workbooks.Open(src, 0, True)               # FileName, UpdateLinks, ReadOnly
            wb.ExportAsFixedFormat(0, out)                      # xlTypePDF
            wb.Close(False)
        finally:
            app.Quit()
    else:
        sys.exit(2)


if __name__ == "__main__":
    main(*sys.argv[1:4])
