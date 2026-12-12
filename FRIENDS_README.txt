CONVERT APP - quick start
=========================

1. Unzip this folder anywhere you like (for example Documents\ConvertApp).
   Keep all the files together - ConvertApp.exe needs the "_internal" folder next to it.

2. Double-click ConvertApp.exe.

   Windows may show "Windows protected your PC" because the app isn't from a
   big company. If you downloaded it from the official GitHub release, click
   "More info" -> "Run anyway". (Never do this for a copy from anyone else.)

3. A small round icon appears in the system tray (bottom-right, maybe under the ^ arrow).

HOW TO USE
----------
Start dragging any file in File Explorer or on the desktop, and while you are
still holding it:

   SHIFT  ->  Convert wheel   (e.g. PDF -> Word, PNG, JPG, Markdown, PowerPoint...)
   CTRL   ->  Tools wheel     (compress, crop, resize, rotate, extract text, read QR...)

Move onto a segment and let go. The new file is saved in your Downloads folder
(your original file is never changed). Let go in the middle to cancel.

No drag handy? Right-click the tray icon -> "Convert a file..." / "Tools for a file...".

CLOSE / AUTO-START
------------------
Right-click the tray icon -> Quit.
Right-click the tray icon -> "Start with Windows" to launch it automatically.

EXTRAS (optional)
-----------------
- Microsoft Office installed? Word/PowerPoint/Excel -> PDF will use it for an exact layout.
- Video/audio conversions need FFmpeg:  open PowerShell and run   winget install ffmpeg

UNINSTALL
---------
Untick "Start with Windows", quit the app, and delete the folder.

PRIVACY
-------
Everything happens on your own PC. The app never uploads your files anywhere.
It watches only the mouse button and the Shift/Ctrl keys, to know when to show the wheel.
Source code: see the GitHub page you downloaded this from.
