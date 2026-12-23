# SleepWatch

SleepWatch tells you in plain words how well your Windows laptop slept, and what kept it awake if it did not. It reads the sleep report that Windows already keeps, and it changes nothing.

![The answer at the top: something kept the laptop awake, it was Wi-Fi, and it lost 31% in 9 hours. Below it, a chart of the battery used in each night.](docs/answer.png)

All pictures show the built-in example with made-up data.

## Who it is for

You close a full laptop in the evening and find it warm, or nearly empty, in the morning. Most recent laptops use a kind of sleep called Modern Standby. In this sleep, Wi-Fi, a driver or an app can keep the laptop busy without you noticing. Windows writes down what happened, but its own report is made for engineers. SleepWatch turns it into an answer.

## Install

You need Windows 10 or 11.

With [uv](https://docs.astral.sh/uv/), which also brings Python along:

    uv tool install https://github.com/nobackhand/windows-sleepwatch/archive/refs/heads/main.zip
    sleepwatch

With pip, if you have Python 3.11 or newer:

    py -m pip install https://github.com/nobackhand/windows-sleepwatch/archive/refs/heads/main.zip
    py -m sleepwatch

SleepWatch uses one library, [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter), for its window.

## The first time

1. Start SleepWatch. If you only want to look around, choose **See the example**.
2. Choose **Read my sleep report**. Windows asks for administrator permission, because only administrators may read the sleep report. The prompt names a tool that belongs to Windows, powercfg, as the program that needs it.
3. Answer Yes. After a moment you see how the last night went. If you answer No, nothing happens and you can go on looking around.

The next time, SleepWatch opens with the last result and needs no permission until you want a new report.

You can also start it with `sleepwatch --example`, or open a report you already have with `sleepwatch report.xml`.

## How to read it

**The answer** at the top is about the last night: the newest rest of two hours or more. **Your nights** compares it with the nights before. Choose a night to see its times, its battery use, what was busy, and what you can try.

![A list of nights. One is open and shows the times, the battery, the deep sleep and the busiest parts.](docs/nights.png)

**The details** are for those who want to know more:

| Word | What it means |
| --- | --- |
| DRIPS | Deepest runtime idle platform state. The deepest sleep, in which the laptop uses almost no power. |
| SW DRIPS | How much of the time the software was ready for deep sleep. |
| HW DRIPS | How much of the time the hardware really was in deep sleep. |
| mW | Milliwatts, the power used on average. |

How SleepWatch judges a night:

| | On battery: used per hour | Plugged in: time in deep sleep |
| --- | --- | --- |
| Slept well | up to 0.8% | 80% or more |
| Light sleep | up to 1.5% | 50% or more |
| Slept badly | more | less |

On battery, the battery decides. Deep sleep decides if the battery says nothing. These limits are rules of thumb chosen for SleepWatch, not official ones. A part of the laptop is named as the cause if it was busy for at least 10% of a night that was not good. That is a strong hint, not a proof.

The window follows the light or dark look of Windows, and works with the keyboard:

| Key | What it does |
| --- | --- |
| Tab, Enter | Move to a button or a night, and use it |
| F5 | Read a new report |
| Ctrl+O | Open a report file |
| Esc | Stop waiting |
| Arrow keys, Page Up, Page Down, Home, End | Scroll |

![The details in the dark look: one line per day shows when the laptop was in use, asleep or switched off.](docs/days-dark.png)

## Common problems

**"This laptop uses the older kind of sleep (S3)."** In S3 almost everything is off, so there is little to go wrong and Windows records no reasons. SleepWatch can only show the battery use, if Windows recorded it.

**"This computer has no battery."** On a desktop PC, sleep cannot drain anything. SleepWatch is made for laptops.

**"Windows has not recorded any sleep yet."** Let the laptop sleep for a night and read the report again.

**"Windows did not note which part was responsible."** Newer versions of Windows 11 do not always write this into the report. Try a night in airplane mode and with everything unplugged, then bring things back one at a time.

**"This is the web page version of the report."** Windows makes a web page by default. SleepWatch needs the XML version. In a terminal opened as administrator:

    powercfg /sleepstudy /xml /output "%USERPROFILE%\Documents\report.xml"

**The permission prompt does not appear.** It can hide behind the window. Look for a flashing shield in the taskbar.

**The command `sleepwatch` is not found.** Open a new terminal, or run `uv tool update-shell` once. With pip, use `py -m sleepwatch`.

## What it does not do

- It does not repair anything and changes no settings. It tells you where to look.
- It does not run in the background and does not start with Windows.
- It shows only what Windows recorded, for up to 28 days.
- It does not work well with screen readers, because its window toolkit does not support them. **Copy as text** gives you the whole result as plain text.

## Privacy

SleepWatch sends nothing out. It has no account, no statistics and no search for updates.

A sleep report from Windows contains the **name of your computer and serial details** of its hardware. Please never post one, and do not attach one to a question or a bug report. If you want to show your result to somebody, use **Copy as text**: the name of your computer and the serial numbers of its batteries are not in it. It does contain the times when your laptop slept, and the devices and apps that were busy, by the names Windows gives them. So read it before you share it.

The report from Windows is not kept. As soon as SleepWatch has read it, it is overwritten with the few values that SleepWatch shows. These are kept in one file, so that you see them the next time:

    %LOCALAPPDATA%\SleepWatch\last-result.json

If reading is interrupted, for example because you close SleepWatch in the middle or Windows needs longer than three minutes, the report from Windows can stay behind as `report-from-windows.xml` in the same folder. It is emptied the next time SleepWatch starts.

There is no log file. To remove SleepWatch, run `uv tool uninstall windows-sleepwatch` or `py -m pip uninstall windows-sleepwatch`, and delete the folder `%LOCALAPPDATA%\SleepWatch`.

Administrator rights are used for exactly one command, `powercfg /sleepstudy`. SleepWatch itself never gets them. You can check this in [windows.py](src/sleepwatch/windows.py), which is the only part that asks for them.

## For developers

    uv run pytest

The tests use made-up reports. One test asks Windows for a real one, but only on the test machines of GitHub. On Linux they need a screen, for example `xvfb-run uv run pytest`.

## License

[MIT](LICENSE)
