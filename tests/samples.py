"""Made-up sleep reports of several kinds. No value in here comes from a real computer."""

HOUR = 3600 * 10_000_000  # one hour in the time steps of Windows

HEAD = '<?xml version="1.0" encoding="utf-8"?>\n<SleepStudy xmlns="http://schemas.microsoft.com/sleepstudy/2012">'

BATTERY = """
  <Batteries>
    <Battery>
      <Id>Example</Id>
      <Manufacturer>Fabrikam</Manufacturer>
      <SerialNumber>MADE-UP-SERIAL</SerialNumber>
      <Chemistry>LiP</Chemistry>
      <DesignCapacity>80000</DesignCapacity>
      <FullChargeCapacity>72000</FullChargeCapacity>
      <CycleCount>77</CycleCount>
    </Battery>
  </Batteries>"""


def system(standby: str = "1", role: str = "Mobile") -> str:
    return f"""
  <SystemInformation>
    <ComputerName>MADE-UP-NAME</ComputerName>
    <SystemManufacturer>Fabrikam</SystemManufacturer>
    <PlatformRole>{role}</PlatformRole>
    <ConnectedStandby>{standby}</ConnectedStandby>
  </SystemInformation>"""


def study(entries: str, battery: str = BATTERY, about: str | None = None, drains: str = "") -> str:
    return (f"{HEAD}{system() if about is None else about}\n  <ScenarioInstances>{entries}\n  </ScenarioInstances>"
            f"{drains}{battery}\n</SleepStudy>\n")


# Everything in attributes: two nights and a day of use.
ATTRIBUTES = study(f"""
    <RecentUsageInstance Timestamp="2031-05-11T20:30:00Z" LocalTimestamp="2031-05-11T21:30:00" Duration="{8 * HOUR}"
      Ac="0" Type="ConnectedStandby" ChargeCapacity="60000" Discharge="2160" FullChargeCapacity="72000"
      SwDripsPercent="95.0" HwDripsPercent="91.0" ExitReason="Lid">
      <Activators>
        <Activator Name="Fabrikam Wireless 500" Type="Network" ActivePercent="4.5" />
        <Activator Name="\\\\USB\\VID_0000&amp;PID_0001\\MADEUPSERIAL" Type="USB" ActivePercent="0.4" />
      </Activators>
    </RecentUsageInstance>
    <RecentUsageInstance Timestamp="2031-05-12T21:00:00Z" LocalTimestamp="2031-05-12T22:00:00" Duration="{4 * HOUR}"
      Ac="0" Type="ConnectedStandby" Discharge="14400" SwDripsPercent="40.0" HwDripsPercent="10.0" ExitReason="Timer">
      <Activators><Activator Name="Fabrikam Wireless 500" Type="Network" ActivePercent="62" /></Activators>
    </RecentUsageInstance>
    <RecentUsageInstance LocalTimestamp="2031-05-12T06:00:00" Duration="{14 * HOUR}" Ac="1" Type="Active"
      Discharge="55" />""")

# Windows 11 24H2 and later: screen off, then sleep, with the deep sleep times in records.
STATES = study(f"""
    <RecentUsageInstance LocalTimestamp="2031-06-03T07:00:00" Duration="{5 * HOUR}" Ac="0" Type="Active" />
    <OsStateInstance Type="Screen Off" Ac="0" LocalTimestamp="2031-06-02T22:30:00" Duration="{HOUR // 2}"
      ExitReason="Transition To Sleep" EntryRemainingCapacity="50400" EntryFullCapacity="72000"
      ExitRemainingCapacity="50040">
      <CustomData><OSStateCustomData><OSStateRecord Name="AC Power" Value="0" /></OSStateCustomData></CustomData>
    </OsStateInstance>
    <OsStateInstance Type="Sleep" Ac="0" LocalTimestamp="2031-06-02T23:00:00" Duration="{8 * HOUR}"
      ExitReason="Input Keyboard" EntryRemainingCapacity="50040" EntryFullCapacity="72000"
      ExitRemainingCapacity="47520">
      <CustomData><OSStateCustomData>
        <OSStateRecord Name="Non-HW DRIPS Time" Value="{HOUR}" />
        <OSStateRecord Name="SW DRIPS Time" Value="{HOUR * 76 // 10}" />
        <OSStateRecord Name="HW DRIPS Time" Value="{HOUR * 7}" />
        <OSStateRecord Name="Networking In Standby" Value="Disconnected" />
      </OSStateCustomData></CustomData>
    </OsStateInstance>
    <OsStateInstance Type="Sleep" Ac="0" LocalTimestamp="2031-06-01T13:00:00" Duration="{HOUR // 10}"
      ExitReason="Timer" EntryRemainingCapacity="60000" ExitRemainingCapacity="59990">
      <CustomData><OSStateCustomData>
        <OSStateRecord Name="SW DRIPS Time" Value="0" /><OSStateRecord Name="HW DRIPS Time" Value="0" />
      </OSStateCustomData></CustomData>
    </OsStateInstance>
    <OsStateInstance Type="Shutdown" LocalTimestamp="2031-06-01T09:00:00" Duration="{HOUR}" />
    <OsStateInstance Type="Report Generated" LocalTimestamp="2031-06-03T12:00:00" Duration="0" />""")

# Everything in child elements, durations in seconds, no namespace.
CHILDREN = """<SleepStudy>
  <SystemInformation><ConnectedStandby>1</ConnectedStandby></SystemInformation>
  <SleepSessions>
    <SleepSession>
      <Type>ModernStandby</Type>
      <StartTime>2031-07-01T22:00:00</StartTime><EndTime>2031-07-02T06:00:00</EndTime><Duration>28800</Duration>
      <EnergyDrain rateInMw="-300" percent="4" />
      <SwLowPowerState percent="97.5" /><HwLowPowerState percent="94,5" />
      <ExitReason>Mouse</ExitReason>
      <Activators><Activator name="Fabrikam Modem" type="Network" activePercent="3" /></Activators>
    </SleepSession>
    <SleepSession>
      <Type>ModernStandby</Type>
      <StartTime>2031-07-02T23:00:00</StartTime><EndTime>2031-07-03T07:00:00</EndTime>
      <SwLowPowerState percent="45" /><HwLowPowerState percent="0.0" />
      <Activators><Activator name="NoHwDrips.InternalBlocker" type="Firmware" activePercent="88" /></Activators>
    </SleepSession>
    <SleepSession><Type>Active</Type><StartTime>2031-07-02T08:00:00</StartTime><Duration>30</Duration></SleepSession>
  </SleepSessions>
  <Batteries><Battery><DesignCapacity>40000</DesignCapacity><FullChargeCapacity>36000</FullChargeCapacity>
    <CycleCount>9</CycleCount></Battery></Batteries>
</SleepStudy>"""

NO_SLEEP = study(
    f"""
    <OsStateInstance Type="Shutdown" LocalTimestamp="2031-08-01T21:00:00" Duration="{9 * HOUR}" />
    <RecentUsageInstance LocalTimestamp="2031-08-02T06:00:00" Duration="{12 * HOUR}" Type="Active" Ac="1" />""",
    drains="""
  <EnergyDrains>
    <Drain LocalStartTimestamp="2031-08-02T06:00:00" LocalEndTimestamp="2031-08-02T09:00:00"
      StartChargeCapacity="36000" EndChargeCapacity="72000" Ac="1" />
    <Drain LocalStartTimestamp="2031-08-02T09:00:00" LocalEndTimestamp="2031-08-02T12:00:00"
      StartChargeCapacity="72000" EndChargeCapacity="54000" Ac="0" />
  </EnergyDrains>""")

DESKTOP = study(f'<RecentUsageInstance LocalTimestamp="2031-08-02T06:00:00" Duration="{HOUR}" Type="Active" Ac="1" />',
                battery="<Batteries />", about=system("0", "Desktop"))

S3 = study(f"""
    <OsStateInstance Type="Sleep" Ac="0" LocalTimestamp="2031-09-01T23:00:00" Duration="{8 * HOUR}"
      EntryRemainingCapacity="36000" ExitRemainingCapacity="35280" />""", about=system("0"))

S3_EMPTY = study("", about=system("0"))

# Words translated, but the deep sleep times are there.
FOREIGN = study(f"""
    <OsStateInstance Type="Mode veille" Ac="0" LocalTimestamp="2031-10-01T23:00:00" Duration="{8 * HOUR}"
      ExitReason="Bouton d’alimentation – 電源" EntryRemainingCapacity="36000" ExitRemainingCapacity="34560">
      <OSStateRecord Name="SW DRIPS Time" Value="{HOUR * 72 // 10}" />
      <OSStateRecord Name="HW DRIPS Time" Value="{HOUR * 68 // 10}" />
    </OsStateInstance>""")

ALL_GOOD_FILES = {"attributes": ATTRIBUTES, "states": STATES, "children": CHILDREN, "no sleep": NO_SLEEP,
                  "desktop": DESKTOP, "s3": S3, "s3 empty": S3_EMPTY, "foreign": FOREIGN}
