from chardet.universaldetector import UniversalDetector
import os
import shutil
import zipfile
import tempfile
import re
import json
import subprocess
import requests
import hashlib
from datetime import datetime
from urllib.parse import urljoin


def add_zip(arch, add_folder, mode, root_zip_folder=''):
    z = zipfile.ZipFile(arch, mode, zipfile.ZIP_DEFLATED, True)
    for root, dirs, files in os.walk(add_folder):
        for file in files:
            # Создание относительных путей и запись файлов в архив
            path = os.path.join(root, file)
            len_rm = len(add_folder)
            z.write(path, root_zip_folder + path[len_rm:])
    z.close()
    print('created zip', arch)


def encode_bx(filename, encoding_from='utf-8', encoding_to='windows-1251', original_file=''):
    with open(filename, 'r', encoding=encoding_from) as fr:
        with open(filename + '.tmp', 'w', encoding=encoding_to) as fw:
            for line in fr:
                fw.write(line)
    shutil.copyfile(filename + '.tmp', filename)
    os.remove(filename + '.tmp')
    print('converting ', original_file, 'from', encoding_from, 'to', encoding_to)


def check_encoding(file_path):
    detector = UniversalDetector()
    with open(file_path, 'rb') as fh:
        for line in fh:
            detector.feed(line)
            if detector.done:
                break
        detector.close()
    return {'charset': detector.result['encoding'], 'path': file_path}


def get_files(file_path, copy_dir):
    for name in os.listdir(file_path):
        if not os.path.isdir(os.path.join(file_path, name)):
            shutil.copyfile(os.path.join(file_path, name), os.path.join(copy_dir, name))
            if os.path.join('lang', 'ru') in os.path.join(file_path, name) or 'description.ru' in name:
                res = check_encoding(os.path.join(copy_dir, name))
                if res['charset'] not in ('utf-8', 'ascii'):
                    raise Exception('incorrect charset: ' + res['charset'] + ' from file ' + res['path'])
                else:
                    encode_bx(os.path.join(copy_dir, name), original_file=os.path.join(file_path, name))
        else:
            if not os.path.isdir(os.path.join(copy_dir, name)):
                os.mkdir(os.path.join(copy_dir, name))
            get_files(os.path.join(file_path, name), os.path.join(copy_dir, name))


def build_main(module_path, zip_name, folder=".last_version/"):
    version = get_module_version(module_path)
    if not version:
        raise Exception('is bitrix module? path: ' + module_path)
    print('creating ', zip_name, 'module version', version)
    tmp_dir = tempfile.mkdtemp()
    get_files(module_path, tmp_dir)
    add_zip(zip_name, tmp_dir, "w", folder)
    shutil.rmtree(tmp_dir)


def get_module_version(module_path, encoding_file='utf-8'):
    version = False
    version_file = os.path.join(module_path, 'install/version.php')
    if not os.path.isfile(version_file):
        print("not version file", version_file)
        return version
    with open(version_file, 'r', encoding=encoding_file) as fv:
        for line in fv:
            if 'VERSION' in line and not 'VERSION_DATE' in line:
                try:
                    ob_re = re.search(re.compile("([0-9.]+)"), line)
                    version = ob_re.group(1)
                    if len(version) < 3:
                        version = False
                except Exception as e:
                    print(e)
                    version = False
    return version


def get_config():
    conf_file = 'bxbuildtools.json'
    full_path = os.path.join('../', conf_file)
    if os.path.exists(full_path):
        with open(full_path, 'r') as file:
            json_data = json.load(file)
            require_key = [
                'module_path',
                'updates_path',
                'output_path',
                'lang_prefix',
                'git_path'
            ]
            for key in require_key:
                if not (key in json_data):
                    raise Exception(key + " is required key in " + conf_file)
            return json_data
    else:
        print("not found config", full_path)
    return False


def get_hashes(updates_path):
    mark_path = os.path.join(updates_path, 'marked_hashes.json')
    json_data = {}
    if os.path.exists(mark_path):
        with open(mark_path, 'r') as file:
            json_data = json.load(file)
    return json_data


def get_changed(updates_path, prepare_version):
    hashes_data = get_hashes(updates_path)
    conf = get_config()
    git_path = os.path.abspath(conf['git_path'])
    if prepare_version in hashes_data:
        command = 'git diff --name-only ' + hashes_data[prepare_version]
        run = subprocess.run(command, capture_output=True, cwd=git_path)
        return [str(path) for path in run.stdout.decode().strip().split("\n")]
    else:
        return []


def set_last_hash():
    """
    запись хеша контрольной точки текущей версии
    для последующей проверки изменений файлов при билде следующей версии
    """
    conf = get_config()
    git_path = os.path.abspath(conf['git_path'])
    updates_path = os.path.abspath(conf['updates_path'])
    mark_path = os.path.join(updates_path, 'marked_hashes.json')
    module_path = os.path.abspath(conf['module_path'])
    version = get_module_version(module_path)
    json_data = {}
    if os.path.exists(mark_path):
        with open(mark_path, 'r') as file:
            json_data = json.load(file)
    command = 'git rev-parse HEAD'
    run = subprocess.run(command, capture_output=True, cwd=git_path)
    json_start = json_data.copy()
    json_data[version] = run.stdout.decode().strip()
    with open(mark_path, "w") as outfile:
        json.dump(json_data, outfile)
    if version in json_start:
        if json_start[version] == json_data[version]:
            print("hash", json_data[version], "for version", version, "not updated", sep=" ")
        else:
            print("update hash", json_data[version], "for version", version, sep=" ")
    else:
        print("new hash", json_data[version], "for version", version, sep=" ")


def split_path(path, dirs=()):
    if path == '':
        return dirs
    temp_dir = os.path.split(path)
    if len(temp_dir) == 1:
        return dirs
    elif temp_dir[1] == '':
        return (temp_dir[0],) + dirs
    return split_path(temp_dir[0], temp_dir[1:] + dirs)


def debug_enabled(options, conf):
    value = options.get('log', options.get('debug', ''))
    if not value and isinstance(conf, dict):
        value = conf.get('debug_log', '')
    return str(value).lower() in ('1', 'true', 'yes')


def debug_save(conf, debug, name, content):
    """Сохранение HTML-страниц/ответов ЛК маркетплейса для отладки
    в D:\git\1tools\send_log\<module>\ (вне папки модуля)"""
    if not debug:
        return
    module_dir = os.path.basename(os.path.normpath(conf['module_path']))
    log_dir = os.path.join(r'D:\git\1tools\send_log', module_dir)
    if not os.path.isdir(log_dir):
        os.makedirs(log_dir)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    path = os.path.join(log_dir, ts + '_' + name + '.html')
    with open(path, 'w', encoding='utf-8', errors='ignore') as f:
        f.write(content)
    print('log saved', path)


def get_media_files(conf, module_page, debug=False):
    """
    Сопоставление полей формы карточки модуля с файлами из output_path:
    icon.* -> input IMAGE; screen1..N -> существующие слоты IMG[<id>] (замена),
    излишки -> IMG[] (новые скрины), незаполненные старые слоты -> IMG_del[<id>] (удаление).
    Возвращает (files_dict_for_requests, del_fields_dict).
    """
    names = []
    for tag in re.findall(r'<input[^>]*type="file"[^>]*>', module_page):
        m = re.search(r'name="([^"]+)"', tag)
        if m:
            names.append(m.group(1))
    output_path = os.path.abspath(conf['output_path'])
    # отдельная папка для скринов: <output_path>/screens/ (если есть)
    screens_path = os.path.join(output_path, 'screens')
    if not os.path.isdir(screens_path):
        screens_path = output_path
    exts = ('.png', '.jpg', '.jpeg', '.gif')
    media = []
    fields = {}
    icon_name = next((n for n in names if n == 'IMAGE' or 'icon' in n.lower()), None)
    # существующие слоты скриншотов IMG[<id>] в порядке следования на странице
    slot_ids = re.findall(r'name="IMG\[(\d+)\]"\s+size="\d+"\s+type="file"', module_page)
    if not slot_ids:
        slot_ids = re.findall(r'name="IMG\[(\d+)\]"', module_page)
    icon_files = [f for f in os.listdir(output_path)
                  if f.lower().startswith('icon.') and f.lower().endswith(exts)]
    screen_files = sorted(f for f in os.listdir(screens_path)
                          if f.lower().startswith('screen') and f.lower().endswith(exts))
    if icon_name and icon_files:
        media.append((icon_name, (icon_files[0], open(os.path.join(output_path, icon_files[0]), 'rb'))))
    elif icon_files:
        print('not found icon input in form, skip icon', icon_files[0])
    if screen_files:
        if slot_ids:
            for idx, f in enumerate(screen_files):
                if idx < len(slot_ids):
                    # замена существующего скрина
                    media.append(('IMG[' + slot_ids[idx] + ']', (f, open(os.path.join(screens_path, f), 'rb'))))
                else:
                    # новые скрины сверх существующих слотов
                    media.append(('IMG[]', (f, open(os.path.join(screens_path, f), 'rb'))))
            # слоты без нового файла — помечаем на удаление
            for idx in range(len(screen_files), len(slot_ids)):
                m = re.search(r'name="IMG_del\[' + slot_ids[idx] + r'\]"\s+value="(\d+)"', module_page)
                if m:
                    fields['IMG_del[' + slot_ids[idx] + ']'] = m.group(1)
        else:
            for f in screen_files:
                media.append(('IMG[]', (f, open(os.path.join(screens_path, f), 'rb'))))
    elif slot_ids:
        print('not found screen files, keep existing screenshots')
    if debug:
        print('media files:', [(n, f[0]) for n, f in media],
              'screen slots:', slot_ids, 'del fields:', fields)
    return media, fields


def sync_screens(conf, module_page, debug=False, force=False):
    """
    Синхронизация скриншотов карточки с файлами в <output_path>/screens/.
    Сравнение по sha256: неизменённые скрины не перезаливаются.
    Логика:
      - слот карточки с совпадающим хешем -> не трогаем;
      - локальный файл без пары на карточке -> новый, в IMG[] (добавление);
      - слот без совпадающего локального файла -> замена следующим новым файлом,
        если новых нет - IMG_del (удаление).
    Возвращает (media, del_fields) как get_media_files.
    """
    output_path = os.path.abspath(conf['output_path'])
    screens_path = os.path.join(output_path, 'screens')
    if not os.path.isdir(screens_path):
        screens_path = output_path
    exts = ('.png', '.jpg', '.jpeg', '.gif')
    media = []
    fields = {}

    # текущие скрины карточки: [(slot_id, img_url)]
    slots = re.findall(
        r'name="IMG\[(\d+)\]"\s+size="\d+"\s+type="file">.*?src="([^"]+?)"',
        module_page, re.DOTALL)
    if not slots:
        slots = re.findall(r'name="IMG\[(\d+)\]".*?src="([^"]+?)"', module_page, re.DOTALL)

    local_files = sorted(f for f in os.listdir(screens_path)
                         if f.lower().endswith(exts) and not f.startswith('.'))
    if not local_files and slots:
        print('no screen files, keep existing screenshots')
        return media, fields

    def file_hash(path):
        with open(path, 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()

    local_hashes = {}
    for f in local_files:
        local_hashes[f] = file_hash(os.path.join(screens_path, f))

    # хеши картинок карточки (с кешем, чтобы не скачивать каждый раз)
    cache_path = os.path.join(screens_path, '.screens_state.json')
    cache = {}
    if os.path.isfile(cache_path):
        try:
            with open(cache_path, 'r') as f:
                cache = json.load(f)
        except Exception:
            cache = {}
    cache_dirty = False
    slot_hashes = {}
    for slot_id, img_url in slots:
        if img_url in cache:
            slot_hashes[slot_id] = cache[img_url]
            continue
        try:
            r = requests.get(urljoin('https://partners.1c-bitrix.ru/', img_url), timeout=30)
            h = hashlib.sha256(r.content).hexdigest()
            cache[img_url] = h
            cache_dirty = True
            slot_hashes[slot_id] = h
        except Exception as e:
            print('can\'t download card screenshot', img_url, e)
            slot_hashes[slot_id] = None
    if cache_dirty:
        with open(cache_path, 'w') as f:
            json.dump(cache, f)

    matched_urls_by_local = {}
    for f, lh in local_hashes.items():
        for slot_id, sh in slot_hashes.items():
            if sh == lh:
                matched_urls_by_local[f] = slot_id
                break
    matched_locals = set(matched_urls_by_local)
    if debug:
        unchanged = {s: f for f, s in matched_urls_by_local.items()}
        print('unchanged slots:', unchanged)

    new_files = [f for f in local_files if f not in matched_locals]

    if len(local_files) == len(slots) and not new_files:
        if not force:
            print('screens unchanged, skip upload')
            return media, fields
        # принудительная перезагрузка: все слоты заменяются локальными файлами
        print('force reload all screens')
        for idx, slot in enumerate(slots):
            f = local_files[idx]
            media.append(('IMG[' + slot[0] + ']', (f, open(os.path.join(screens_path, f), 'rb'))))
            print('replace slot', slot[0], '->', f)
        if debug:
            print('media files:', [(n, f[0]) for n, f in media])
        return media, fields

    matched_slot_ids = set(matched_urls_by_local.values())
    for slot_id, img_url in slots:
        if slot_id in matched_slot_ids:
            continue
        if slot_hashes.get(slot_id) is None:
            continue
        if new_files:
            f = new_files.pop(0)
            media.append(('IMG[' + slot_id + ']', (f, open(os.path.join(screens_path, f), 'rb'))))
            print('replace slot', slot_id, '->', f)
        else:
            m = re.search(r'name="IMG_del\[' + slot_id + r'\]"\s+value="(\d+)"', module_page)
            if m:
                fields['IMG_del[' + slot_id + ']'] = m.group(1)
                print('delete slot', slot_id)
    for f in new_files:
        media.append(('IMG[]', (f, open(os.path.join(screens_path, f), 'rb'))))
        print('add new screen', f)
    if debug:
        print('media files:', [(n, f[0]) for n, f in media], 'del fields:', fields)
    return media, fields


def parse_success_text(tx):
    result = {
        'success_text': '',
        'alert_text': ''
    }

    # 1. Поиск текста успешного выполнения (ваш оригинальный регулярный перевод)
    regex_ok = re.compile(
        r'<span\sclass=(?:"|\')text-success(?:"|\')>([^<]+\s(?:<strong>)[^<]+(?:</strong>)\s[^<]+|[^<]+)</span>')
    t_ok = re.findall(regex_ok, tx)
    if t_ok:
        t_ok_text = t_ok[0]
        t_ok_text = t_ok_text.replace('<strong>', '').replace('</strong>', '')
        result['success_text'] = t_ok_text.strip()

    # 2. Поиск предупреждения перед формой
    regex_alert = re.compile(
        r'<section\sclass="bx-ui-alert[^"]*">.*?<p\sclass="paragraph-15[^"]*">(.*?)</p>',
        re.DOTALL
    )
    t_alert = re.findall(regex_alert, tx)
    if t_alert:
        # Очищаем текст от переносов строк и лишних пробелов по краям
        result['alert_text'] = t_alert[0].strip()

    return result['success_text']+' '+result['alert_text']


def send_update(options):
    url_start = 'https://partners.1c-bitrix.ru/personal/modules/edit.php'
    url = 'https://partners.1c-bitrix.ru/personal/modules/deploy.php'
    url_ver = 'https://partners.1c-bitrix.ru/personal/modules/update.php'
    conf = get_config()
    module_id = conf['module_path'].replace('../bitrix/modules/', '')[0:-1]
    for _ in range(0, 10):
        module_id = module_id.replace('./', '/')
    module_id = module_id.replace('/', '')
    url_start += '?ID=' + module_id
    url += '?ID=' + module_id
    debug = debug_enabled(options, conf)
    if debug:
        print('debug log enabled')

    if 'user' in options:
        auth_data = {"login": options["user"], "password": options["password"]}
    elif not 'market_auth' in conf:
        raise Exception('auth data for marketplace not found')
    elif os.path.exists(conf['market_auth']):
        with open(conf['market_auth'], 'r') as file:
            auth_data = json.load(file)

    session = requests.Session()
    resp = session.get(url_start, headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/75.0.3770.143 Safari/537.36'
    })
    # print(url_start)

    authFormData = {
        'AUTH_FORM': 'Y',
        'TYPE': 'AUTH',
        'USER_LOGIN': auth_data['login'],
        'USER_PASSWORD': auth_data['password'],
        'USER_REMEMBER': 'Y',
        'Login': 'Войти'
    }
    # print(authFormData)

    # авторизация
    request = session.post(url_start, authFormData)
    module_page = request.text
    debug_save(conf, debug, 'auth_page', module_page)
    sess_id = re.match(r'.*id="sessid"\svalue="([0-9a-z]+)".*', module_page.replace("\n", ""))
    if not sess_id:
        sess_id = re.match(r'.*bitrix_sessid\'\:\'([0-9a-z]+)\'.*', module_page.replace("\n", ""))
    if not sess_id:
        sess_id = re.match(r'.*bitrix_sessid\"\:\"([0-9a-z]+)\".*', module_page.replace("\n", ""))
    print('find session id', sess_id.group(1))
    # print(sess_id)
    # print(module_page)

    if 'get_page' in options:
        # только снять HTML карточки модуля (без каких-либо post-запросов)
        debug_save(conf, True, 'module_page', module_page)
        print('module page saved, exit (get_page mode)')
        return

    # архивы сборки
    last_version = get_module_version(conf['module_path'])
    if not last_version:
        raise Exception('not updated version')
    arch_path = os.path.join(conf['output_path'], 'update', last_version + '.zip')
    arch_path_full = os.path.join(conf['output_path'], '.last_version.zip')
    arch_path_report = os.path.join(conf['output_path'], 'security-journal.json')
    if not os.path.isfile(arch_path):
        raise Exception('not updated version')

    if 'add_version' in options:
        # подготовка запроса на добавление версии
        updater_data = {
            'sessid': sess_id.group(1),
            'ID': module_id,
            'submit': 'Загрузить'
        }
        files = {
            'update': (last_version + '.zip', open(arch_path, "rb"))
        }
        # запрос на добавление версии
        try:
            r = session.post(url, updater_data, files=files)
            debug_save(conf, debug, 'add_version_response', r.text)
            t_ok_text = parse_success_text(r.text)
            print('send', url, t_ok_text)
        except Exception as e:
            raise Exception('upload version error')

    if 'set_stable' in options:
        # подготовка обновления архива модуля
        updater_data_ver = {
            'sessid': sess_id.group(1),
            'ID': module_id,
            'last_version': 'stable',
            'submit': 'Загрузить'
        }
        try:
            r = session.post(url_ver, updater_data_ver)
            debug_save(conf, debug, 'set_stable_response', r.text)
            t_ok_text = parse_success_text(r.text)
            print('send', url_ver, t_ok_text)
        except Exception as e:
            raise Exception('upload version error')

    if 'edit_module' in options:
        fields = {
            "sessid": sess_id.group(1),
            "ID": module_id,
            "edit_module": "Y",
            "apply": "Y",
			"publish": "Y"
        }
        # сбор полей редактора
        jsFields = ['descriptionRU', 'INSTALLRU', 'SUPPORTRU', 'EULA_LINK']
        field = None
        regex = r"(?:(?:var config.*)(descriptionRU)(?:.*?;$)(?:\W*\w*\W\w* = ')(.*?(?=';)))|(?:(?:var config.*)(INSTALLRU)(?:.*?;$)(?:\W*\w*\W\w* = ')(.*?(?=';)))|(?:(?:var config.*)(SUPPORTRU)(?:.*?;$)(?:\W*\w*\W\w* = ')(.*?(?=';)))|(?:(?:var config.*)(EULA_LINK)(?:.*?;$)(?:\W*\w*\W\w* = ')(.*?(?=';)))"
        matches = re.finditer(regex, module_page, re.MULTILINE | re.IGNORECASE)
        for matchNum, match in enumerate(matches, start=1):
            for groupNum in range(0, len(match.groups())):
                groupNum = groupNum + 1
                group = match.group(groupNum)
                if group in jsFields:
                    field = group
                elif field:
                    fields[field] = re.sub(r'\\(.)', r'\1', group)
                    file_content = os.path.join(conf['output_path'], field + '.txt')
                    if os.path.isfile(file_content):
                        with open(file_content, "r", encoding='utf-8') as f:
                            fields[field] = f.read()
                    field = None

        module_page = " ".join(module_page.split())

        fields['licenses'] = re.findall(r'name="licenses\[\]"\svalue="([0-9A-Z]+)"\schecked', module_page)

        sel_fields = ('mtype', 'category')
        for _ in sel_fields:
            fields[_] = []
            regex1 = re.compile(r'name="' + _ + '\[\]".*?</select>')
            sel = re.findall(regex1, module_page)
            if len(sel):
                regex2 = re.compile(r'option\svalue="([^"]+)"\sselected')
                fields[_] = re.findall(regex2, sel[0])

        check_fields = ('active', 'publish', 'COMPATIBLE_PHP8', 'COMPATIBLE_PHP82', 'COMPATIBLE_PGSQL', 'SITE24', 'COMPOSITE', 'ADAPT',
                        'PARTNER_DISCOUNT',
                        'freeModuleDemo', 'freeModule', 'USE_SUPPORT_DEFAULT_TEXT', 'DETAIL_DISCUSSIONS_OFF', 'YA_METRIKA')
        for _ in check_fields:
            fields[_] = ''
            regex = re.compile(r'name="' + _ + '"(?:\s(?:id|size)="[^"]+")?\svalue="([^"]+)"\schecked')
            _res = re.findall(regex, module_page)
            if len(_res):
                fields[_] = _res[0]
                file_content = os.path.join(conf['output_path'], _ + '.txt')
                if os.path.isfile(file_content):
                    with open(file_content, "r", encoding='utf-8') as f:
                        fields[_] = f.read()
        # опция совместимости с PHP 8.2 всегда включена
        fields['COMPATIBLE_PHP82'] = 'Y'
        # публикация всегда включена
        fields['publish'] = 'Y'

        # PHP/PostgreSQL-совместимость всегда отмечена активной
        for _ in ('COMPATIBLE_PHP8', 'COMPATIBLE_PHP82', 'COMPATIBLE_PGSQL'):
            fields[_] = 'Y'

        inp_fields = ('openLineUrl', 'nameRU', 'PRICERU', 'trial_period', 'NEW_NAME_RU', 'LICENSE_NAME', 'NEW_LICENSE_NAME',
                      'MARKETING_NAME', 'DEMO_LINKRU', 'VIDEO_LINKRU', 'googleAnalytics', 'YA_METRIKA_COUNTER', 'P_SORT')
        for _ in inp_fields:
            fields[_] = ''
            regex = re.compile(r'name="' + _ + '"(?:\s(?:id|size)="[^"]+")?\svalue="([^"]+)"')
            _res = re.findall(regex, module_page)
            if len(_res):
                fields[_] = _res[0]
                file_content = os.path.join(conf['output_path'], _ + '.txt')
                if os.path.isfile(file_content):
                    with open(file_content, "r", encoding='utf-8') as f:
                        fields[_] = f.read()

        files = {
            'update': ('.last_version.zip', open(arch_path_full, "rb"))
        }
        # иконка из output_path; скрины из <output_path>/screens/ —
        # только новые/изменённые (сравнение по sha256)
        icon_files = [f for f in os.listdir(os.path.abspath(conf['output_path']))
                      if f.lower().startswith('icon.') and f.lower().endswith(('.png', '.jpg', '.jpeg', '.gif'))]
        icon_name = next((n for n in re.findall(r'name="([^"]+)"',
                           ' '.join(re.findall(r'<input[^>]*type="file"[^>]*>', module_page)))
                          if n == 'IMAGE' or 'icon' in n.lower()), None)
        if icon_name and icon_files:
            files[icon_name] = (icon_files[0], open(os.path.join(conf['output_path'], icon_files[0]), 'rb'))
        elif icon_files:
            print('not found icon input in form, skip icon', icon_files[0])
        media_files, del_fields = sync_screens(conf, module_page, debug=debug)
        fields.update(del_fields)
        if media_files:
            files.update(media_files)
        # запрос на обновление данных решения
        try:
            r = session.post(url_start, fields, files=files)
            debug_save(conf, debug, 'edit_module_response', r.text)
            t_ok_text = parse_success_text(r.text)
            print('send', url_start, t_ok_text)
        except Exception as e:
            raise Exception('upload module error')

    if 'security_journal' in options:
        # отчет по уязвимостям
        try:
            files = {
                'security_journal_file': ('security-journal.json', open(arch_path_report, "rb"))
            }
            fields = {
                "sessid": sess_id.group(1),
                "ID": module_id,
                "send_security_journal": "Y",
                "security_journal_confirm": "Y"
            }

            r = session.post(url_ver, fields, files=files)
            debug_save(conf, debug, 'security_journal_response', r.text)
            t_ok_text = parse_success_text(r.text)
            print('send', url_ver, t_ok_text)
        except Exception as e:
            raise Exception('upload report error')


def get_all_versions():
    conf = get_config()
    updates_path = os.path.abspath(conf['updates_path'])
    change_log = {'0001.0000.0000': []}
    for name in os.listdir(updates_path):
        if name[-5:] == '.json':
            continue
        else:
            if os.path.isfile(os.path.join(updates_path, str(name), 'description.ru')):
                ver = str(name)
                ver_list = [f'{int(x):04}' for x in ver.split(".")]
                ver_key_str = '.'.join(ver_list)
                change_log[ver_key_str] = []
    sorted_change_log = dict(sorted(change_log.items()))
    cl = []
    for _ in sorted_change_log.keys():
        cl.append('.'.join(str(int(_2)) for _2 in _.split(".")))
    return cl


def add_description():
    conf = get_config()
    updates_path = os.path.abspath(conf['updates_path'])
    module_path = os.path.abspath(conf['module_path'])
    git_path = os.path.abspath(conf['git_path'])
    last_version = get_module_version(module_path)

    all_versions = get_all_versions()
    prepare_version = all_versions[len(all_versions) - 1]
    hashes_data = get_hashes(updates_path)

    new_version_path = os.path.abspath(os.path.join(updates_path, last_version))
    new_version_desc = os.path.join(new_version_path, 'description.ru')
    if not os.path.isfile(new_version_desc):
        with open(new_version_desc, "w", encoding='utf-8') as outfile:
            rows_print = []
            if prepare_version in hashes_data:
                command = 'git log --pretty=format:"%H:::%s"'
                run = subprocess.run(command, capture_output=True, cwd=git_path)
                rows = [str(path) for path in run.stdout.decode().strip().split("\n")]
                for row in rows:
                    row_ar = row.split(":::")
                    _row = row_ar[1]
                    if hashes_data[prepare_version] == row_ar[0]:
                        break
                    if _row[0] == '-' and len(_row) > 10:
                        if _row[-1] == ';':
                            rows_print.append(_row[1:-1].strip())
                        elif row[-1] == '.':
                            rows_print.append(_row[1:-1].strip())
                        else:
                            rows_print.append(_row[1:].strip())
                if not len(rows_print):
                    rows_print.append('обновление ' + str(last_version))
                for _ in rows_print:
                    sep = ";\n"
                    if rows_print[len(rows_print) - 1] == _:
                        sep = "."
                    outfile.write('- ' + _ + sep)
            print("created file", "description.ru", rows_print)
    else:
        print(new_version_desc, "is exists")