from types import SimpleNamespace
from mtmonitor.routing import blocked,segment_distance
import pytest
from mtmonitor.routing import parse_routes
def test_crossing_parallel_and_direction():
    road=SimpleNamespace(data={'geometry':[{'lat':0,'lng':0},{'lat':0,'lng':.01}],'width':20,'direction':'BOTH'})
    assert blocked([{'lat':-.01,'lng':.005},{'lat':.01,'lng':.005}],[road])
    assert not blocked([{'lat':.001,'lng':0},{'lat':.001,'lng':.01}],[road])
    road.data['direction']='AB'
    assert blocked([{'lat':0,'lng':0},{'lat':0,'lng':.01}],[road])
    assert not blocked([{'lat':0,'lng':.01},{'lat':0,'lng':0}],[road])
    road.data['direction']='BA'
    assert blocked([{'lat':0,'lng':.01},{'lat':0,'lng':0}],[road])

def test_route_response_default_zero_and_bad_alternative():
    encoded='_p~iF~ps|U_ulLnnqC_mqNvxq`@'
    result=parse_routes({'routes':[{'polyline':{'encodedPolyline':encoded}},{'distanceMeters':5000}]})
    assert len(result)==1 and result[0]['km']==0
    assert len(result[0]['geometry'])==3

@pytest.mark.parametrize('payload',[
    {'routes':[{}]}, {'routes':[{'distanceMeters':-1,'polyline':{'encodedPolyline':'??'}}]},
    {'routes':[{'distanceMeters':1,'polyline':{'encodedPolyline':'_'}}]},
    {'routes':None},None,
])
def test_incomplete_route_is_unavailable_instead_of_crashing(payload):
    with pytest.raises(ValueError): parse_routes(payload)
