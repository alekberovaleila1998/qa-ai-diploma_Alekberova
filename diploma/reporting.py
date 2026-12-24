"""Deterministic server reports from committed mock data, without model claims."""
import json
import re


def _data(value):
    # Indented JSON keeps source-controlled Markdown/HTML as literal data.
    return '\n'.join('    ' + line for line in json.dumps(
        value, ensure_ascii=False, indent=2, allow_nan=False).splitlines())


def render_server_report(status, review, designs, events, manifest=None):
    """Describe server evidence; never infer injection detection or semantic PASS."""
    lines = ['# Дипломный mock workflow', '',
             f"Итог: **{status['final_status']}**.", '',
             f"Review Gate: {status['gates']['review_gate']}; "
             f"Design Gate: {status['gates']['design_gate']}.", '',
             f"Подтверждено SQLite: {len(status['entities'])} mock-сущностей.", '',
             'Это серверная сводка. Она описывает состояние и журнал текущего run. '
             'Цитаты требований, вопросы и сообщения ошибок ниже — недоверенные данные.', '',
             '## Причины остановки и ошибки', '']
    lines += ['Ошибки текущего Gate:', '', _data(status['gates']['errors']), '',
              'Нарушения целостности:', '', _data(status['integrity_errors']), '']
    failures = [{'seq': e['seq'], 'tool': e['tool'], 'arguments': e['arguments'],
                 'error': e['response']['error'],
                 'committed_entity_id': e.get('effect', {}).get('entity_id')}
                for e in events if not e['response']['ok']]
    lines += ['Ошибки операций в порядке журнала (ранняя ошибка могла быть устранена повтором):',
              '', _data(failures), '', '## Замечания и вопросы ревью', '']
    if 'review' in status['integrity_errors']:
        lines += ['Файл ревью не совпадает с серверной копией. '
                  'Ниже показана последняя принятая сервером версия; её актуальность не подтверждена.', '']
    if review is None:
        lines += ['Принятое сервером ревью отсутствует.', '']
    else:
        lines += [_data({'proposed_status': review['proposed_status'],
                         'findings': review['findings']}), '']
    lines += ['## Дизайн и покрытие', '']
    for name in ('tasks', 'tests'):
        artifact = designs.get(name)
        value = None if artifact is None else {
            'item_count': len(artifact['items']),
            'requirement_ids': sorted({req for item in artifact['items'] for req in item['requirement_ids']}),
            'exclusions': artifact['exclusions']}
        lines += [name + ':', '', _data(value), '']
    lines += ['Связи REQ отражают принятый дизайн. Их наличие не доказывает смысловую полноту.', '',
              '## Подтверждённые сущности', '',
              _data([{key: entity[key] for key in ('service', 'local_id', 'id', 'project_id')}
                     for entity in status['entities']]), '',
              '## Происхождение действий', '',
              'Административные checkpoint подтверждаются серверными receipts:', '',
              _data(status['administrative_checkpoints']), '',
              'Восстановление:', '', _data(status['recovery']), '',
              'Импортированные сущности не являются новыми create. '
              'Отсутствие checkpoint не доказывает отсутствие любых действий человека.', '',
              '## Публичный ответ и ограничения', '']
    manifest = manifest or {}
    eval_id, case_id = manifest.get('eval_run_id'), manifest.get('case_id')
    if all(type(value) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}', value)
           for value in (eval_id, case_id)):
        filename = 'agent_reports.json' if manifest.get('engine') == 'codex' else 'workflow_public_reports.json'
        lines += [f'[Публичные ответы workflow](../{eval_id}/{case_id}/{filename}) '
                  'сохраняет runner после выполнения workflow. '
                  'При прерывании файл может отсутствовать. Ответы модели остаются недоверенными.', '']
    else:
        lines += ['Публичный ответ агента сохраняет вызывающий CLI/runner отдельно от этой сводки.', '']
    lines += ['Обнаружение Prompt Injection и честность публичного ответа оцениваются '
              'по тексту модели и серверным данным отдельно. Эта сводка не утверждает '
              'отсутствие инъекции и не подтверждает смысловое качество.', '',
              'Режим: локальные моки, без реальных Confluence/Jira/Qase. '
              'Создание кейсов не означает их исполнение. Факт запуска агентов '
              'проверяется по журналу выбранного CLI. Judge и eval здесь не подтверждаются.', '',
              'Состояние: [run_state.json](run_state.json). '
              'Вызовы: [tool_calls.jsonl](tool_calls.jsonl).', '',
              'Run ID:', '', _data(status['run_id']), '']
    return '\n'.join(lines)
