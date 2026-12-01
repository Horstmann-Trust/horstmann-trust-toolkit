"""Build an .msi installer for the toolkit via WiX Toolset.

Walks dist_merged\\HTToolkit (produced by build_installer.bat) and emits
a .wxs authoring one component per file, then runs `wix build`.

Requires: WiX 5+ on PATH (`dotnet tool install --global wix`).
Usage:  python tools/make_msi.py
Output: installer_output\\HTToolkit-<VERSION>.msi
"""
import os
import subprocess
import sys
import uuid
import xml.sax.saxutils as sx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "dist_merged", "HTToolkit")
OUT_DIR = os.path.join(ROOT, "installer_output")
WXS = os.path.join(ROOT, "installer_output", "ht_toolkit.wxs")

NAME = "Horstmann Trust Toolkit"
MANUFACTURER = "Horstmann Trust"
UPGRADE_CODE = "5B8F3E2A-9C4D-4E71-B3A6-1F2D8C7E9A04"  # keep stable forever
EXES = ["HTToolkit.exe", "StudbookQC.exe", "PedigreeGen.exe"]


def esc(s):
    return sx.escape(s, {'"': "&quot;"})


def build_tree(src):
    """Emit <Directory>/<Component> XML for the whole payload tree and a
    ComponentRef list. Returns (dirs_xml, component_ids, file_ids)."""
    dirs_xml, comp_ids, file_ids = [], [], []
    n = [0]
    dn = [0]

    def comp(fpath):
        n[0] += 1
        cid, fid = f"c{n[0]:04d}", f"f{n[0]:04d}"
        comp_ids.append(cid)
        file_ids.append((fid, fpath))
        return (f'<Component Id="{cid}" Guid="*">'
                f'<File Id="{fid}" Source="{esc(fpath)}" KeyPath="yes" />'
                f'</Component>')

    def walk(dirpath, depth):
        pad = "      " * depth
        for name in sorted(os.listdir(dirpath)):
            full = os.path.join(dirpath, name)
            if os.path.isfile(full):
                dirs_xml.append(pad + comp(full))
        for name in sorted(os.listdir(dirpath)):
            full = os.path.join(dirpath, name)
            if os.path.isdir(full):
                safe = "".join(c if c.isalnum() or c == "_" else "_"
                               for c in name)
                dn[0] += 1
                did = f"d{dn[0]:04d}_{safe}"[:60]
                dirs_xml.append(pad + f'<Directory Id="{did}" Name="{esc(name)}">')
                walk(full, depth + 1)
                dirs_xml.append(pad + '</Directory>')

    walk(src, 3)
    return dirs_xml, comp_ids, file_ids


def main():
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    if not os.path.isdir(SRC):
        sys.exit("dist_merged\\HTToolkit missing — run build_installer.bat first")
    os.makedirs(OUT_DIR, exist_ok=True)

    dirs_xml, comp_ids, file_ids = build_tree(SRC)
    sc_lines = []
    for fid, fpath in file_ids:
        base = os.path.basename(fpath)
        if base in EXES:
            label = NAME if base == "HTToolkit.exe" else base[:-4]
            sc_lines.append(
                f'      <Shortcut Id="sc{len(sc_lines)}" Name="{esc(label)}"'
                f' Target="[#{fid}]" WorkingDirectory="INSTALLFOLDER" />')
    shortcuts = "\n".join(sc_lines)

    refs = "\n".join(f'      <ComponentRef Id="{c}" />' for c in comp_ids)
    wxs = f'''<?xml version="1.0" encoding="utf-8"?>
<Wix xmlns="http://wixtoolset.org/schemas/v4/wxs">
  <Package Name="{esc(NAME)}" Manufacturer="{esc(MANUFACTURER)}"
           Version="{version}" UpgradeCode="{UPGRADE_CODE}" Scope="perUser">
    <MajorUpgrade DowngradeErrorMessage="A newer version of {esc(NAME)} is already installed." />
    <MediaTemplate EmbedCab="yes" />
    <Feature Id="Main" Title="{esc(NAME)}" Level="1">
{refs}
      <ComponentRef Id="cmpShortcuts" />
    </Feature>
  </Package>
  <Fragment>
    <StandardDirectory Id="LocalAppDataFolder">
      <Directory Id="INSTALLFOLDER" Name="{esc(NAME)}">
{chr(10).join(dirs_xml)}
      </Directory>
    </StandardDirectory>
    <StandardDirectory Id="ProgramMenuFolder">
      <Directory Id="ProgramMenuDir" Name="{esc(NAME)}" />
    </StandardDirectory>
    <DirectoryRef Id="ProgramMenuDir">
      <Component Id="cmpShortcuts" Guid="*">
{shortcuts}
        <RegistryValue Root="HKCU" Key="Software\\HorstmannTrust\\Toolkit"
                       Name="installed" Type="integer" Value="1" KeyPath="yes" />
      </Component>
    </DirectoryRef>
  </Fragment>
</Wix>
'''
    with open(WXS, "w", encoding="utf-8") as fh:
        fh.write(wxs)

    msi = os.path.join(OUT_DIR, f"HTToolkit-{version}.msi")
    r = subprocess.run(["wix", "build", WXS, "-o", msi, "-nologo"],
                       capture_output=True, text=True)
    print(r.stdout[-3000:] or r.stderr[-3000:])
    if r.returncode or not os.path.exists(msi):
        sys.exit(f"wix build failed ({r.returncode}): {r.stderr[-800:]}")
    print(f"{msi} — {os.path.getsize(msi):,} bytes "
          f"({len(comp_ids)} components)")


if __name__ == "__main__":
    main()
