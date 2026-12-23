import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOKS = ROOT / 'addon' / 'hooks'
P_MARK = 'export const PHRASES_JSON = '
C_MARK = 'export const PHRASE_CASES_JSON = '


def _norm(s: str) -> str:
    return s.replace('\r\n', '\n').rstrip('\n')


def _embedded() -> tuple[str, str]:
    text = _norm((HOOKS / 'phrase_data.ts').read_text(encoding='utf-8'))
    head, cases = text.split('\n' + C_MARK)
    phrases = head.split('\n' + P_MARK)[1]
    return phrases, cases


def test_embedded_phrases_equal_the_source():
    phrases, _ = _embedded()
    assert phrases == _norm((ROOT / 'phrases.json').read_text(encoding='utf-8'))


def test_embedded_cases_equal_the_source():
    _, cases = _embedded()
    assert cases == _norm((ROOT / 'tests' / 'phrase_cases.json').read_text(encoding='utf-8'))


def _importers(root):
    return [f.name for f in root.rglob('*')
            if f.is_file() and f.suffix in ('.ts', '.tsx', '.js', '.mjs') and not re.search(r'\.test\.[a-z]+$', f.name)
            and f.name != 'phrase_data.ts' and 'phrase_data' in f.read_text(encoding='utf-8')]


def test_no_shipped_module_imports_phrase_data():
    assert _importers(HOOKS) == []


def test_the_import_scan_reaches_subfolders(tmp_path):  # P9
    (tmp_path / 'sub').mkdir()
    (tmp_path / 'sub' / 'x.ts').write_text("import { PHRASES_JSON } from '../phrase_data'\n", encoding='utf-8')
    assert _importers(tmp_path) == ['x.ts']
