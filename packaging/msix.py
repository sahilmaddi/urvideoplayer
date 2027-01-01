"""Lay out the Microsoft Store package next to an assembled app folder.

    python packaging/msix.py dist/URVideoPlayer 1.0.0

The identity is the one Partner Center assigned (Product management > Product identity); forks can set
STORE_NAME, STORE_PUBLISHER and STORE_PUBLISHER_DISPLAY. The Store signs the package itself.
"""
import os
import shutil
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr, escape

src, version = Path(sys.argv[1]), sys.argv[2]
name = os.environ.get("STORE_NAME") or "MaddiSahil.URVideoPlayer"
publisher = os.environ.get("STORE_PUBLISHER") or "CN=B7B5D958-CB82-401B-9931-A4DDF7AB86A6"
display = os.environ.get("STORE_PUBLISHER_DISPLAY") or "MaddiSahil"
TYPES = ("mp4 mkv webm avi mov wmv flv m4v mpg mpeg ts m2ts mts vob ogv 3gp asf divx "
         "mp3 flac wav aac m4a ogg opus wma aiff ac3 mka ape").split()
shutil.copytree(Path(__file__).parent / "assets", src / "Assets", dirs_exist_ok=True)
(src / "store.txt").write_text("Microsoft Store build\n")
types = "".join(f"<uap:FileType>.{t}</uap:FileType>" for t in TYPES)
(src / "AppxManifest.xml").write_text(f"""<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap rescap">
  <Identity Name={quoteattr(name)} Publisher={quoteattr(publisher)} Version="{version}.0" ProcessorArchitecture="x64"/>
  <Properties>
    <DisplayName>URVideoPlayer</DisplayName>
    <PublisherDisplayName>{escape(display)}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.17763.0" MaxVersionTested="10.0.26100.0"/>
  </Dependencies>
  <Resources><Resource Language="en-us"/></Resources>
  <Applications>
    <Application Id="App" Executable="URVideoPlayer.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="URVideoPlayer" Description="Video player with live AI upscaling"
        BackgroundColor="transparent" Square150x150Logo="Assets\\Square150x150Logo.png"
        Square44x44Logo="Assets\\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="Assets\\Wide310x150Logo.png"/>
      </uap:VisualElements>
      <Extensions>
        <uap:Extension Category="windows.fileTypeAssociation">
          <uap:FileTypeAssociation Name="media">
            <uap:DisplayName>Media file</uap:DisplayName>
            <uap:SupportedFileTypes>{types}</uap:SupportedFileTypes>
          </uap:FileTypeAssociation>
        </uap:Extension>
      </Extensions>
    </Application>
  </Applications>
  <Capabilities>
    <Capability Name="internetClient"/>
    <rescap:Capability Name="runFullTrust"/>
  </Capabilities>
</Package>
""", "utf-8")
print("manifest for", name, publisher)
