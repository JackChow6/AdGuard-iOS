"""Isolated UI check. No real account, order, remote market or Telegram connection."""
import tkinter as tk, tkinter.font as f,sys,time,tempfile,traceback,ctypes,math
from pathlib import Path
sys.path.insert(0,str(Path('desktop/core').resolve()))
import desktop
import win32gui,win32ui
from PIL import Image

root=tk.Tk()
errors=[]
root.report_callback_exception=lambda *info:errors.append(''.join(traceback.format_exception(*info)))
profile=Path(tempfile.mkdtemp())/'test'
rt=desktop.PC(profile)
try:
    ui=desktop.App(root,rt)
    root.report_callback_exception=lambda *info:errors.append(''.join(traceback.format_exception(*info)))
    root.maxsize(1920,1080)
    root.geometry('1320x900+0+0')
    print('Fonts', [x for x in f.families() if 'YaHei' in x or 'SimSun' in x])
    s=rt.invoke('state')
    s['health'].update(telegram='已连接',market='已连接')
    s['mobile']['telegram_diagnostics'].update(received=18,stage='实时监听')
    s['mobile']['market_diagnostics'].update(stage='实时接收标记价格',symbols=324,last_quote=time.time())
    s['mobile']['running']=True
    s['telegram_groups']=[dict(id=str(-1001000-i),name=name,selected=i==0) for i,name in enumerate(['合约信号 · 示例','Market Notes','BTC 观察组','Crypto Research','策略研究室','量化交流','Signal Desk'])]
    s['equity']='1028.45';s['statistics']['realized']='28.45'
    for i,p in enumerate(s['performance']['daily']):
        p['cumulative']=str([0,2,2,5,8,6,8,9,6,5,3,4,4,7,8,13,11,10,15,14,17,19,18,23,24,22,21,25,25,28.45][i])
    ex=s['exchange']
    ex.update(environment='DEMO',connected=True,gtc_count=1,gtc_managed=1,gtc_message='DOGEUSDT GTC @ 0.045790 等待成交或取消')
    ex['auto'].update(enabled=True,state='READY',settings={'entry_mode':'GTC'},message='GTC 已开启')
    ex['account']=dict(availableBalance='982.64',totalMarginBalance='1001.82',updated=time.time(),
        positions=[dict(symbol='BTCUSDT',positionAmt='0.001',entryPrice='68200',markPrice='68300',unRealizedProfit='0.10',liquidationPrice='63102')])
    ex['orders']=[dict(clientOrderId='demo',symbol='DOGEUSDT',side='SELL',type='LIMIT',timeInForce='GTC',price='0.045790',origQty='800',executedQty='0',state='NEW',protection_state='GTC_WAIT')]
    ui.render(s)
    ui.note.config(text='界面预览    /    模拟示例数据     ·     非真实交易记录')
    dst=Path('preview');dst.mkdir(exist_ok=True)
    for tab in (0,3,1,2,4):
        ui.tabs.select(tab)
        root.update();root.update_idletasks()
        cv=ui.tabs.items[tab][2]
        print('Page',tab,'view',cv.winfo_width(),cv.winfo_height(),'content',cv.cget('scrollregion'))
        if tab not in (0,3):continue
        hwnd=root.winfo_id();dc=win32gui.GetWindowDC(hwnd)
        base=win32ui.CreateDCFromHandle(dc);mem=base.CreateCompatibleDC()
        w,h=root.winfo_width(),root.winfo_height()
        bmp=win32ui.CreateBitmap();bmp.CreateCompatibleBitmap(base,w,h);mem.SelectObject(bmp)
        assert ctypes.windll.user32.PrintWindow(hwnd,mem.GetSafeHdc(),3)
        Image.frombuffer('RGB',(w,h),bmp.GetBitmapBits(True),'raw','BGRX',0,1).save(dst/f'page{tab}.png')
        mem.DeleteDC();base.DeleteDC();win32gui.ReleaseDC(hwnd,dc);win32gui.DeleteObject(bmp.GetHandle())
    root.geometry('1000x610+0+0')
    for i in ui.tabs.tabs():
        ui.tabs.select(i);root.update()
        cv=ui.tabs.items[i][2]
        print("Compact",i,cv.winfo_width(),cv.cget("scrollregion"))
    if errors:raise RuntimeError(errors[:2])
finally:
    root.destroy();rt.finish()
