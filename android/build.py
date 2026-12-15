from pathlib import Path
import os,subprocess,zipfile,tempfile
root=Path(__file__).resolve().parent
sdk=Path(os.environ['ANDROID_HOME'])
jdk=Path(os.environ['JAVA_HOME'])/'bin'
tools=Path(os.environ.get('CM_BUILD_TOOLS',sdk/'build-tools/35.0.0'))
platform=sdk/'platforms/android-35/android.jar'
if not platform.exists():platform=sdk/'android-35/android.jar'
out=root.parent/'static/downloads/CampusMatch.apk'
out.parent.mkdir(exist_ok=True)
def run(*args):
    executable,*params=args
    if os.name!='nt':
        executable=executable.with_suffix('')
    def native(p):
        if isinstance(p,Path) and p.drive==Path.cwd().drive:
            return os.path.relpath(p)
        return str(p)
    subprocess.run([str(executable),*map(native,params)],check=True)
with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
 d=Path(tmp);pkg=d/'base.apk';classes=d/'classes';classes.mkdir()
 run(tools/'aapt.exe','package','-f','-M',root/'AndroidManifest.xml','-S',root/'res','-I',platform,'-F',pkg)
 run(jdk/'javac.exe','-encoding','UTF-8','-source','8','-target','8','-bootclasspath',str(platform)+os.pathsep+str(tools/'core-lambda-stubs.jar'),'-d',classes,root/'MainActivity.java')
 run(jdk/'java.exe','-cp',tools/'lib/d8.jar','com.android.tools.r8.D8','--lib',platform,'--min-api','24','--output',d,*classes.rglob('*.class'))
 with zipfile.ZipFile(pkg,'a') as z:z.write(d/'classes.dex','classes.dex')
 run(tools/'zipalign.exe','-f','4',pkg,d/'aligned.apk')
 signer=[jdk/'java.exe','-jar',tools/'lib/apksigner.jar']
 run(*signer,'sign','--ks',os.environ['CM_KEYSTORE'],'--ks-pass','env:CM_STORE_PASS','--v4-signing-enabled','false','--out',out,d/'aligned.apk')
 run(*signer,'verify','--verbose','--print-certs',out)
 run(tools/'zipalign.exe','-c','4',out)
