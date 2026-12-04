import subprocess, time, win32gui
subprocess.run(['tasklist','/FI','IMAGENAME eq xiadan.exe'], capture_output=True)
subprocess.run(['tasklist','/FI','IMAGENAME eq hexin.exe'], capture_output=True)

print('=== 所有可见顶层窗口 ===')
def cb(hwnd, _):
    if win32gui.IsWindowVisible(hwnd):
        title = win32gui.GetWindowText(hwnd)
        cls = win32gui.GetClassName(hwnd)
        rect = win32gui.GetWindowRect(hwnd)
        if title:
            print(f'  hwnd={hwnd} rect={rect} title="{title}" cls="{cls}"')
win32gui.EnumWindows(cb, None)