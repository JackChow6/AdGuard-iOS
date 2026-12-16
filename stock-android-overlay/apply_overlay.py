"""Apply read-only observation overlay to verified original source at CI build."""
import pathlib,shutil,sys,xml.etree.ElementTree as ET
root=pathlib.Path(sys.argv[1]);overlay=pathlib.Path(__file__).resolve().parent
app=root/"app/src/main"
src=app/"java/cn/stockassistant/pro"
if not src.is_dir():raise SystemExit("Original Java package missing")
shutil.copyfile(overlay/"LeaderWatchActivity.java",src/"LeaderWatchActivity.java")
shutil.copyfile(overlay/"LeaderResearch.java",src/"LeaderResearch.java")
shutil.copyfile(overlay/"DepthResearch.java",src/"DepthResearch.java")
shutil.copyfile(overlay/"DepthMonitor.java",src/"DepthMonitor.java")
manifest=app/"AndroidManifest.xml"
ns="http://schemas.android.com/apk/res/android"
ET.register_namespace("android",ns)
a=lambda k:"{"+ns+"}"+k
tree=ET.parse(manifest);m=tree.getroot();application=m.find("application")
if application is None:raise SystemExit("No application element")
if not any(x.get(a("name"))=="android.permission.INTERNET" for x in m.findall("uses-permission")):
    m.insert(0,ET.Element("uses-permission",{a("name"):"android.permission.INTERNET"}))
name="cn.stockassistant.pro.LeaderWatchActivity"
if any(x.get(a("name")) in (name,".LeaderWatchActivity") for x in application.findall("activity")):
    raise SystemExit("Duplicate observation activity")
act=ET.SubElement(application,"activity",{a("name"):name,a("exported"):"true",a("label"):"龙头观察"})
intent=ET.SubElement(act,"intent-filter")
ET.SubElement(intent,"action",{a("name"):"android.intent.action.MAIN"})
ET.SubElement(intent,"category",{a("name"):"android.intent.category.LAUNCHER"})
tree.write(manifest,encoding="utf-8",xml_declaration=True)
print("Read-only launcher activity added; original launcher preserved")
