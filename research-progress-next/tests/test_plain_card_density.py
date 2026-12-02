import pytest

from research_weekly.project_card_edition import _validate_reading


def test_reader_does_not_need_to_compare_a_list_of_metrics():
    fact = '开发集平均误差7.806，另有8.023、9.1、0.4；尚未独立验证。'
    item = {'text': fact, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    with pytest.raises(ValueError, match='数字过多'):
        _validate_reading({'result': item}, {'results:0': fact})
    item['text'] = '开发数据上的平均误差为7.806，需要用独立数据再验证。'
    assert _validate_reading({'result': item}, {'results:0': fact})['result'] == item


@pytest.mark.parametrize('term', ['均方根误差', '秩相关系数', '概率模型', 'RMSE', 'MAE', 'LoRA'])
def test_more_technical_metrics_stay_in_the_original_evidence(term):
    fact = f'{term}仅在开发数据中做过测试。'
    item = {'text': fact, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    with pytest.raises(ValueError, match='日常语言'):
        _validate_reading({'result': item}, {'results:0': fact})
    item['text'] = '目前只用开发过程中的数据做过测试。'
    assert _validate_reading({'result': item}, {'results:0': fact})['result']['evidence'][0]['quote'] == fact
