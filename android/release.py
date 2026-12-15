from pathlib import Path
import hashlib, os, subprocess, sys
from xml.etree import ElementTree

root = Path(__file__).resolve().parents[1]
os.chdir(root)
manifest = ElementTree.parse('android/AndroidManifest.xml').getroot()
attr = '{http://schemas.android.com/apk/res/android}'
version = manifest.get(attr+'versionName')
tag = 'android-v'+version
apk = Path('static/downloads/CampusMatch.apk')
repo = 'oyj123321/campus-match'
fingerprint = '7fb60ecfa10d05c807c9aaf9e2f942e22579c94086807eee9a06d3dd4dd868fa'

def check(*args):
    return subprocess.check_output(args, text=True).strip()

if manifest.get('package') != 'cn.com.campusmatch.app':
    sys.exit('Unexpected package name')
if os.getenv('GITHUB_REF_NAME') == tag+'-verify' and '--publish' not in sys.argv:
    tag += '-verify'
if check('git','status','--porcelain','--','android') or check('git','rev-parse',tag+'^{commit}') != check('git','rev-parse','HEAD'):
    sys.exit('Build from the clean tagged commit '+tag)
if os.environ.get('GITHUB_ACTIONS') and os.getenv('GITHUB_REF') != 'refs/tags/'+tag:
    sys.exit('Check release tag')
subprocess.run([sys.executable,'android/build.py'],check=True)
tools = Path(os.getenv('CM_BUILD_TOOLS',Path(os.environ['ANDROID_HOME'])/'build-tools/35.0.0'))
info=check('java','-jar',str(tools/'lib/apksigner.jar'),'verify','--print-certs',str(apk))
if 'Signer #1 certificate SHA-256 digest: '+fingerprint not in info:
    sys.exit('Unexpected signing certificate')
checksum = apk.with_suffix('.apk.sha256')
checksum.write_text(hashlib.sha256(apk.read_bytes()).hexdigest()+'  CampusMatch.apk\n', encoding='ascii')
if '--publish' in sys.argv:
    subprocess.run(['gh','release','create',tag,str(apk),str(checksum),'--repo',repo,
        '--verify-tag','--title','CampusMatch 安卓版 '+version,
        '--notes-file','android/release-notes.md','--latest'],check=True)
