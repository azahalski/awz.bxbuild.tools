import sys
sys.path.append("../")
try:
	from bxbuild.tools import *
except:
	from tools import *

import requests

args = sys.argv
options = {}
lastarg = ''
for _ in args:
    if lastarg:
        if lastarg == 'u':
            lastarg = 'user'
        if lastarg == 'p':
            lastarg = 'password'
        options[lastarg] = _
        lastarg = ''
    else:
        if _[0] == '-':
            lastarg = _[1:]

conf = get_config()
url_start = 'https://partners.1c-bitrix.ru/personal/modules/edit.php'
module_id = conf['module_path'].replace('../bitrix/modules/', '')[0:-1]
for _ in range(0, 10):
    module_id = module_id.replace('./', '/')
module_id = module_id.replace('/', '')
url_start += '?ID=' + module_id

auth_data = {"login": options["user"], "password": options["password"]}

session = requests.Session()
session.get(url_start, headers={
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/75.0.3770.143 Safari/537.36'
})
request = session.post(url_start, {
    'AUTH_FORM': 'Y',
    'TYPE': 'AUTH',
    'USER_LOGIN': auth_data['login'],
    'USER_PASSWORD': auth_data['password'],
    'USER_REMEMBER': 'Y',
    'Login': 'Войти'
})
module_page = request.text
sess_id = re.match(r'.*id="sessid"\svalue="([0-9a-z]+)".*', module_page.replace("\n", ""))
if not sess_id:
    sess_id = re.match(r'.*bitrix_sessid\'\:\'([0-9a-z]+)\'.*', module_page.replace("\n", ""))

# удаляемые слоты: -slot <id> или -last (последний на странице)
del_fields = {}
if 'slot' in options:
    m = re.search(r'name="IMG_del\[' + options['slot'] + r'\]"\s+value="(\d+)"', module_page)
    if not m:
        raise Exception('slot not found: ' + options['slot'])
    del_fields['IMG_del[' + options['slot'] + ']'] = m.group(1)
elif 'last' in options:
    slot_ids = re.findall(r'name="IMG\[(\d+)\]"', module_page)
    if not slot_ids:
        raise Exception('no screenshot slots found')
    last = slot_ids[-1]
    m = re.search(r'name="IMG_del\[' + last + r'\]"\s+value="(\d+)"', module_page)
    del_fields['IMG_del[' + last + ']'] = m.group(1)

fields = {
    "sessid": sess_id.group(1),
    "ID": module_id,
    "edit_module": "Y",
    "apply": "Y",
    "publish": "Y"
}
jsFields = ['descriptionRU', 'INSTALLRU', 'SUPPORTRU', 'EULA_LINK']
field = None
regex = r"(?:(?:var config.*)(descriptionRU)(?:.*?;$)(?:\W*\w*\W\w* = ')(.*?(?=';)))|(?:(?:var config.*)(INSTALLRU)(?:.*?;$)(?:\W*\w*\W\w* = ')(.*?(?=';)))|(?:(?:var config.*)(SUPPORTRU)(?:.*?;$)(?:\W*\w*\W\w* = ')(.*?(?=';)))|(?:(?:var config.*)(EULA_LINK)(?:.*?;$)(?:\W*\w*\W\w* = ')(.*?(?=';)))"
matches = re.finditer(regex, module_page, re.MULTILINE | re.IGNORECASE)
for match in matches:
    for groupNum in range(0, len(match.groups())):
        group = match.group(groupNum + 1)
        if group in jsFields:
            field = group
        elif field:
            fields[field] = re.sub(r'\\(.)', r'\1', group)
            file_content = os.path.join(conf['output_path'], field + '.txt')
            if os.path.isfile(file_content):
                with open(file_content, "r", encoding='utf-8') as f:
                    fields[field] = f.read()
            field = None

flat = " ".join(module_page.split())
fields['licenses'] = re.findall(r'name="licenses\[\]"\svalue="([0-9A-Z]+)"\schecked', flat)
for _ in ('mtype', 'category'):
    fields[_] = []
    sel = re.findall(r'name="' + _ + '\[\]".*?</select>', flat)
    if sel:
        fields[_] = re.findall(r'option\svalue="([^"]+)"\sselected', sel[0])
for _ in ('active', 'publish', 'COMPATIBLE_PHP8', 'COMPATIBLE_PHP82', 'COMPATIBLE_PGSQL', 'SITE24', 'COMPOSITE', 'ADAPT',
          'PARTNER_DISCOUNT', 'freeModuleDemo', 'freeModule', 'USE_SUPPORT_DEFAULT_TEXT', 'DETAIL_DISCUSSIONS_OFF', 'YA_METRIKA'):
    fields[_] = ''
    _res = re.findall(r'name="' + _ + '"(?:\s(?:id|size)="[^"]+")?\svalue="([^"]+)"\schecked', flat)
    if _res:
        fields[_] = _res[0]

# PHP/PostgreSQL-совместимость всегда отмечена активной
for _ in ('COMPATIBLE_PHP8', 'COMPATIBLE_PHP82', 'COMPATIBLE_PGSQL'):
    fields[_] = 'Y'
for _ in ('openLineUrl', 'nameRU', 'PRICERU', 'trial_period', 'NEW_NAME_RU', 'LICENSE_NAME', 'NEW_LICENSE_NAME',
          'MARKETING_NAME', 'DEMO_LINKRU', 'VIDEO_LINKRU', 'googleAnalytics', 'YA_METRIKA_COUNTER', 'P_SORT'):
    fields[_] = ''
    _res = re.findall(r'name="' + _ + '"(?:\s(?:id|size)="[^"]+")?\svalue="([^"]+)"', flat)
    if _res:
        fields[_] = _res[0]

fields.update(del_fields)
# форма браузером отправляется как multipart (есть file-input'ы);
# эмулируем: пустые части для всех IMG[<id>] и IMG[]
mp_files = []
for slot in re.findall(r'name="(IMG\[\d+\])"', module_page):
    mp_files.append((slot, ('', b'')))
mp_files.append(('IMG[]', ('', b'')))
print('deleting:', del_fields)
r = session.post(url_start, data=fields, files=mp_files)
debug_save(conf, True, 'del_screen_response', r.text)
print('send', url_start, parse_success_text(r.text))
