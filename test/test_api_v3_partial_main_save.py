"""POST /config/main: a partial JSON body changes only what it sends.

The settings forms post every field, and a browser leaves an unchecked box out,
so for a form a missing checkbox means False. JSON API clients send only what
they change. Treating their missing keys as unchecked meant:

- the MQTT bridge's Home Assistant brightness slider (``{"brightness": N}``)
  turned off disable_hardware_pulsing, inverse_colors, show_refresh_rate and
  use_short_date_format on every change;
- the documented timezone/location update turned off web_display_autostart and
  weekly automatic updates.

The v3 forms post JSON as well (htmx json-enc), so they mark themselves with a
hidden ``__form_section`` input; these tests pin both halves of that contract.

Also here: the Vegas cycle-time fields no longer land in display_durations
(and a blank one no longer 400s the Display save), the Raw JSON editor starts
auto-update setup like the General form does, and both schedule POSTs accept
the per-day shape their GETs return.
"""

import threading
import time
import copy
import json
import re
from pathlib import Path

import pytest

from test._api_v3_test_helpers import api_v3_client, api_v3_module  # noqa: F401

REPO = Path(__file__).resolve().parent.parent
PARTIALS = REPO / 'web_interface' / 'templates' / 'v3' / 'partials'

STORED = {
    'web_display_autostart': True,
    'auto_update': {'enabled': True},
    'timezone': 'America/Chicago',
    'plugin_system': {'auto_discover': True, 'auto_load_enabled': True,
                      'development_mode': True},
    'display': {
        'hardware': {'rows': 32, 'cols': 64, 'chain_length': 2, 'brightness': 90,
                     'disable_hardware_pulsing': True, 'inverse_colors': True,
                     'show_refresh_rate': True},
        'runtime': {'gpio_slowdown': 4},
        'use_short_date_format': True,
        'double_sided': {'enabled': True, 'copies': 2, 'axis': 'horizontal'},
        'vegas_scroll': {'enabled': True, 'auto_trim': True,
                         'dynamic_duration_enabled': True,
                         'continuous_scroll': True, 'smooth_scroll': True},
    },
}


@pytest.fixture
def saved(api_v3_module, monkeypatch):
    captured = {}
    api_v3_module.api_v3.config_manager.load_config.side_effect = \
        lambda *a, **k: copy.deepcopy(STORED)

    def fake_save(_manager, config, **_kwargs):
        captured['config'] = config
        return True, ''

    monkeypatch.setattr(api_v3_module, '_save_config_atomic', fake_save)
    from web_interface import auto_update
    monkeypatch.setattr(auto_update, 'start_setup_if_needed', lambda *a, **k: None)
    return captured


def _post_json(client, body):
    return client.post('/api/v3/config/main', data=json.dumps(body),
                       content_type='application/json')


class TestJsonPartialSaves:
    def test_mqtt_bridge_brightness_changes_only_brightness(self, api_v3_client, saved):
        # integrations/mqtt_bridge/ledmatrix_mqtt_bridge.py set_brightness
        resp = _post_json(api_v3_client, {'brightness': 40})
        assert resp.status_code == 200, resp.get_json()
        display = saved['config']['display']
        assert display['hardware']['brightness'] == 40
        assert display['hardware']['disable_hardware_pulsing'] is True
        assert display['hardware']['inverse_colors'] is True
        assert display['hardware']['show_refresh_rate'] is True
        assert display['use_short_date_format'] is True

    def test_timezone_only_keeps_autostart_and_auto_update(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'timezone': 'UTC'})
        assert resp.status_code == 200, resp.get_json()
        config = saved['config']
        assert config['timezone'] == 'UTC'
        assert config['web_display_autostart'] is True
        assert config['auto_update'] == {'enabled': True}

    def test_location_only_keeps_autostart_and_auto_update(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'city': 'Paris', 'country': 'FR'})
        assert resp.status_code == 200, resp.get_json()
        config = saved['config']
        assert config['location'] == {'city': 'Paris', 'country': 'FR'}
        assert config['web_display_autostart'] is True
        assert config['auto_update'] == {'enabled': True}

    @pytest.mark.parametrize('key', ['auto_discover', 'auto_load_enabled', 'development_mode'])
    def test_a_legacy_plugin_system_toggle_is_not_a_general_save(self, api_v3_client, saved, key):
        # These left the General form; a client still sending one must not
        # have the general-settings checkboxes treated as unchecked.
        resp = api_v3_client.post('/api/v3/config/main', data={key: 'on'},
                                  content_type='application/x-www-form-urlencoded')
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['web_display_autostart'] is True
        assert saved['config']['auto_update'] == {'enabled': True}

    def test_vegas_speed_only_keeps_vegas_toggles(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'vegas_scroll_speed': 80})
        assert resp.status_code == 200, resp.get_json()
        vegas = saved['config']['display']['vegas_scroll']
        assert vegas['scroll_speed'] == 80
        for key in ('enabled', 'auto_trim', 'dynamic_duration_enabled',
                    'continuous_scroll', 'smooth_scroll'):
            assert vegas[key] is True, key

    def test_vegas_speed_only_keeps_live_updates_as_stored(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'vegas_scroll_speed': 70})
        assert resp.status_code == 200, resp.get_json()
        assert 'live_refresh' not in saved['config']['display']['vegas_scroll']

    def test_live_updates_can_be_switched_off_and_on(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'vegas_live_refresh': False})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['vegas_scroll']['live_refresh'] is False
        resp = _post_json(api_v3_client, {'__form_section': 'display',
                                          'vegas_scroll_speed': '50',
                                          'vegas_live_refresh': 'on'})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['vegas_scroll']['live_refresh'] is True

    def test_live_games_can_be_kept_in_the_ticker_or_not(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'vegas_live_in_ticker': False})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['vegas_scroll']['live_in_ticker'] is False
        # An unticked box is absent from a submitted form: that is false too.
        resp = _post_json(api_v3_client, {'__form_section': 'display',
                                          'vegas_scroll_speed': '50',
                                          'vegas_live_in_ticker': 'on'})
        assert saved['config']['display']['vegas_scroll']['live_in_ticker'] is True
        resp = _post_json(api_v3_client, {'__form_section': 'display',
                                          'vegas_scroll_speed': '50'})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['vegas_scroll']['live_in_ticker'] is False

    def test_double_sided_axis_only_keeps_enabled(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'double_sided_axis': 'horizontal'})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['double_sided']['enabled'] is True

    def test_json_can_still_turn_a_checkbox_off(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'inverse_colors': False, 'auto_update_enabled': False})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['hardware']['inverse_colors'] is False
        assert saved['config']['display']['hardware']['disable_hardware_pulsing'] is True
        assert saved['config']['auto_update'] == {'enabled': False}

    def test_json_with_charset_is_still_json(self, api_v3_client, saved):
        resp = api_v3_client.post('/api/v3/config/main', data=json.dumps({'brightness': 41}),
                                  content_type='application/json; charset=utf-8')
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['hardware']['brightness'] == 41
        assert saved['config']['display']['hardware']['inverse_colors'] is True

    def test_a_non_object_body_is_refused(self, api_v3_client, saved):
        assert _post_json(api_v3_client, [1, 2]).status_code == 400


class TestFormSavesStillUncheck:
    """Unchecking a box in the UI must still save false."""

    def test_marked_json_form_post_unchecks_missing_display_boxes(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'__form_section': 'display', 'brightness': '40',
                                          'vegas_scroll_speed': '50'})
        assert resp.status_code == 200, resp.get_json()
        display = saved['config']['display']
        for key in ('disable_hardware_pulsing', 'inverse_colors', 'show_refresh_rate'):
            assert display['hardware'][key] is False, key
        assert display['use_short_date_format'] is False
        assert display['vegas_scroll']['enabled'] is False
        assert '__form_section' not in saved['config']

    def test_marked_json_form_post_keeps_checked_boxes(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'__form_section': 'display', 'brightness': '40',
                                          'inverse_colors': 'on'})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['hardware']['inverse_colors'] is True
        assert saved['config']['display']['hardware']['show_refresh_rate'] is False

    def test_marked_general_form_unchecks_autostart_and_auto_update(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'__form_section': 'general', 'timezone': 'UTC'})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['web_display_autostart'] is False
        assert saved['config']['auto_update'] == {'enabled': False}

    def test_form_encoded_post_unchecks_missing_boxes(self, api_v3_client, saved):
        resp = api_v3_client.post('/api/v3/config/main', data={'brightness': '40'},
                                  content_type='application/x-www-form-urlencoded')
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['hardware']['inverse_colors'] is False

    @pytest.mark.parametrize('partial', ['general.html', 'display.html', 'durations.html'])
    def test_every_config_main_form_carries_the_marker(self, partial):
        html = (PARTIALS / partial).read_text(encoding='utf-8')
        form = re.search(r'<form hx-post="/api/v3/config/main".*?</form>', html, re.S)
        assert form, f'{partial} no longer posts to /config/main'
        assert re.search(r'<input type="hidden" name="__form_section" value="\w+">',
                         form.group(0)), f'{partial} form lost its __form_section marker'


class TestVegasCycleDurations:
    def test_cycle_durations_are_not_display_durations(self, api_v3_client, saved):
        resp = api_v3_client.post('/api/v3/config/main', data={
            'vegas_scroll_enabled': 'on', 'vegas_min_cycle_duration': '90',
            'vegas_max_cycle_duration': '300'})
        assert resp.status_code == 200, resp.get_json()
        display = saved['config']['display']
        assert display['vegas_scroll']['min_cycle_duration'] == 90
        assert display['vegas_scroll']['max_cycle_duration'] == 300
        durations = display.get('display_durations', {})
        assert 'vegas_min_cycle_duration' not in durations
        assert 'vegas_max_cycle_duration' not in durations
        assert 'vegas_min_cycle_duration' not in saved['config']

    def test_blank_cycle_duration_does_not_reject_the_save(self, api_v3_client, saved):
        resp = api_v3_client.post('/api/v3/config/main', data={
            'vegas_scroll_enabled': 'on', 'vegas_scroll_speed': '60',
            'vegas_min_cycle_duration': ''})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['vegas_scroll']['scroll_speed'] == 60

    def test_real_display_durations_still_save(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {'clock_duration': '45'})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['display_durations']['clock_duration'] == 45

    def test_per_mode_duration_saves_and_blank_clears_it(self, api_v3_client, saved, api_v3_module):
        # The Rotation page leaves a mode blank to mean "the plugin's own
        # duration"; a saved value overrides the plugin, so blank must remove
        # it rather than 400 or pin a number.
        stored = copy.deepcopy(STORED)
        stored['display']['display_durations'] = {'weather_current': 40, 'clock': 20}
        api_v3_module.api_v3.config_manager.load_config.side_effect =             lambda *a, **k: copy.deepcopy(stored)
        resp = _post_json(api_v3_client, {'__form_section': 'durations',
                                          'duration__clock': '45',
                                          'duration__weather_current': ''})
        assert resp.status_code == 200, resp.get_json()
        assert saved['config']['display']['display_durations'] == {'clock': 45}


class TestMalformedBody:
    """A JSON body that does not parse is the caller's mistake: a 400.

    get_json() raised Werkzeug's BadRequest inside the handler's try, whose
    catch-all answered 500 CONFIG_SAVE_FAILED with "check file permissions"
    advice and logged a traceback at ERROR.
    """

    def test_is_a_400_in_the_raw_routes_shape(self, api_v3_client, saved, api_v3_module):
        api_v3_module.api_v3.config_manager.get_raw_file_content.return_value = {}
        resp = api_v3_client.post('/api/v3/config/main', data='{not json',
                                  content_type='application/json')
        assert resp.status_code == 400
        assert resp.get_json() == {'status': 'error', 'message': 'Invalid JSON in request body'}
        assert 'config' not in saved
        raw = api_v3_client.post('/api/v3/config/raw/main', data='{not json',
                                 content_type='application/json')
        assert (raw.status_code, raw.get_json()) == (400, resp.get_json())

    def test_an_empty_json_post_is_still_no_data(self, api_v3_client, saved):
        resp = api_v3_client.post('/api/v3/config/main', data='',
                                  content_type='application/json')
        assert resp.status_code == 400
        assert resp.get_json()['message'] == 'No data provided'


class TestRawSaveStartsAutoUpdateSetup:
    @pytest.fixture
    def raw_env(self, api_v3_module, monkeypatch):
        cm = api_v3_module.api_v3.config_manager
        cm.get_raw_file_content.return_value = {'timezone': 'UTC', 'auto_update': {'enabled': False}}
        calls = []
        from web_interface import auto_update
        monkeypatch.setattr(auto_update, 'start_setup_if_needed',
                            lambda was, config: calls.append((was, config)) or 'Setup note.')
        return cm, calls

    def test_enabling_from_raw_json_calls_setup(self, api_v3_client, raw_env):
        cm, calls = raw_env
        body = {'timezone': 'UTC', 'auto_update': {'enabled': True}}
        resp = api_v3_client.post('/api/v3/config/raw/main', json=body)
        assert resp.status_code == 200, resp.get_json()
        cm.save_raw_file_content.assert_called_once_with('main', body)
        assert calls == [(False, body)]
        assert 'Setup note.' in resp.get_json()['message']

    def test_previously_enabled_is_passed_through(self, api_v3_client, raw_env):
        cm, calls = raw_env
        cm.get_raw_file_content.return_value = {'auto_update': {'enabled': True}}
        body = {'auto_update': {'enabled': True}}
        assert api_v3_client.post('/api/v3/config/raw/main', json=body).status_code == 200
        assert calls == [(True, body)]


class TestSchedulesAcceptTheirGetShape:
    PER_DAY = {
        'enabled': True, 'mode': 'per-day', 'dim_brightness': 20,
        'days': {
            'monday': {'enabled': True, 'start_time': '21:15', 'end_time': '06:45'},
            'tuesday': {'enabled': False},
            'wednesday': {'enabled': True, 'start_time': '22:00', 'end_time': '05:30'},
            'thursday': {'enabled': True, 'start_time': '20:00', 'end_time': '07:00'},
            'friday': {'enabled': True, 'start_time': '23:00', 'end_time': '08:00'},
            'saturday': {'enabled': True, 'start_time': '23:30', 'end_time': '09:00'},
            'sunday': {'enabled': True, 'start_time': '21:00', 'end_time': '07:00'},
        },
    }

    @pytest.fixture
    def store(self, api_v3_module, monkeypatch):
        state = {'config': {}}
        api_v3_module.api_v3.config_manager.load_config.side_effect = \
            lambda *a, **k: copy.deepcopy(state['config'])

        def fake_save(_manager, config, **_kwargs):
            state['config'] = copy.deepcopy(config)
            return True, ''

        monkeypatch.setattr(api_v3_module, '_save_config_atomic', fake_save)
        return state

    @pytest.mark.parametrize('route,section,extra', [
        ('/api/v3/config/dim-schedule', 'dim_schedule', {'dim_brightness': 20}),
        ('/api/v3/config/schedule', 'schedule', {}),
    ])
    def test_get_output_posts_back_unchanged(self, api_v3_client, store, route, section, extra):
        body = {k: v for k, v in self.PER_DAY.items() if k != 'dim_brightness'}
        body.update(extra)
        store['config'] = {section: copy.deepcopy(body)}
        read = api_v3_client.get(route).get_json()['data']
        resp = api_v3_client.post(route, json=read)
        assert resp.status_code == 200, resp.get_json()
        assert store['config'][section]['days'] == body['days']

    def test_flat_form_keys_still_work(self, api_v3_client, store):
        body = {'enabled': True, 'mode': 'per-day', 'dim_brightness': 25,
                'monday_enabled': 'on', 'monday_start': '19:00', 'monday_end': '06:00'}
        resp = api_v3_client.post('/api/v3/config/dim-schedule', json=body)
        assert resp.status_code == 200, resp.get_json()
        assert store['config']['dim_schedule']['days']['monday'] == {
            'enabled': True, 'start_time': '19:00', 'end_time': '06:00'}


class TestNetworkDisplay:
    A = {'name': 'Shelf', 'address': 'a', 'width': 128, 'height': 32}
    B = {'address': 'b', 'width': 64, 'height': 32, 'fps': 30}

    def test_sending_the_picture(self, api_v3_client, saved):
        resp = _post_json(api_v3_client, {
            'display_role': 'network', 'network_displays': json.dumps([{**self.A, 'address': ' 10.0.0.5 '}]),
            'network_arrangement': 'mirror', 'receiver_server': '', 'receiver_port': ''})
        assert resp.status_code == 200, resp.get_json()
        config = saved['config']
        assert config['displays'] == {'shelf': {
            **self.A, 'address': '10.0.0.5', 'port': 4048, 'fps': 100, 'device': ''}}
        assert config['screens'] == [{'id': 'main', 'arrangement': 'mirror', 'displays': ['shelf']}]
        assert config['display']['output'] == {'type': 'network'}
        assert config['display']['receiver']['enabled'] is False
        assert not {'display_role', 'network_displays', 'receiver_server'} & set(config)

    def test_several_displays(self, api_v3_client, saved):
        body = {'display_role': 'network', 'network_displays': [self.A, self.B],
                'network_arrangement': 'chain', 'double_sided_enabled': False}
        assert _post_json(api_v3_client, body).status_code == 200
        assert saved['config']['screens'][0]['displays'] == ['shelf', 'display-1']
        assert _post_json(api_v3_client, body).get_json()['display_ids'] == ['shelf', 'display-1']
        mirror = {**body, 'network_arrangement': 'mirror'}  # of any size
        assert _post_json(api_v3_client, mirror).status_code == 200
        taller = {'network_displays': [self.A, {**self.B, 'height': 64}]}
        assert _post_json(api_v3_client, {**body, **taller}).status_code == 200
        for change, said in (({**taller, 'double_sided_enabled': True, 'double_sided_copies': 2}, 'different heights'),
                             ({'network_displays': [self.A, {**self.B, 'fps': 'fast'}]}, 'b: the number'),
                             ({'network_displays': []}, 'Add a network display'),
                             ({'double_sided_enabled': True, 'double_sided_copies': 5}, 'double-sided')):
            resp = _post_json(api_v3_client, {**body, **change})
            assert resp.status_code == 400 and said in resp.get_json()['message'], change

    def test_double_sided_alone_is_checked_against_the_displays(
            self, api_v3_client, api_v3_module, saved, monkeypatch):
        monkeypatch.delenv('EMULATOR', raising=False)  # it shows display.hardware instead
        api_v3_module.api_v3.config_manager.load_config.side_effect = lambda: {
            'display': {'output': {'type': 'network'}, 'hardware': {'chain_length': 3}},
            'displays': {'x': self.A}, 'screens': [{'displays': ['x']}]}
        for copies, status in ((3, 400), (2, 200)):
            assert _post_json(api_v3_client, {'double_sided_enabled': True,
                                              'double_sided_copies': copies}).status_code == status

    def test_double_sided_has_to_fit_every_size(self, api_v3_client, api_v3_module, saved, monkeypatch):
        monkeypatch.delenv('EMULATOR', raising=False)
        for width, status in ((self.A['width'] + 1, 400), (self.A['width'] + 2, 200)):
            api_v3_module.api_v3.config_manager.load_config.side_effect = lambda w=width: {
                'display': {'output': {'type': 'network'}, 'hardware': {}},
                'displays': {'x': self.A, 'y': {**self.B, 'width': w}},
                'screens': [{'displays': ['x', 'y']}]}
            assert _post_json(api_v3_client, {'double_sided_enabled': True,
                                              'double_sided_copies': 2}).status_code == status

    def test_a_new_size_of_the_panels_here_has_to_fit_the_displays_beside_them(
            self, api_v3_client, api_v3_module, saved):
        load = api_v3_module.api_v3.config_manager.load_config
        off, shows, unusable = {}, {'enabled': True, 'server': 's'}, {'enabled': True}
        for kind, arrangement, receiver, status in (
                ('panels_and_network', 'chain', off, 400), ('panels_and_network', 'chain', shows, 200),
                ('panels_and_network', 'chain', unusable, 400), ('panels_and_network', 'mirror', off, 400),
                ('panels', 'chain', off, 200), ('network', 'chain', off, 200)):
            load.side_effect = lambda k=kind, a=arrangement, r=receiver: {
                'display': {'receiver': r, 'hardware': {'rows': 32, 'cols': 64, 'chain_length': 2},
                            'output': {'type': k}},
                'displays': {'x': self.A}, 'screens': [{'displays': ['x'], 'arrangement': a}]}
            assert _post_json(api_v3_client, {'rows': 64}).status_code == status, (kind, arrangement)

    def test_a_hidden_list_of_displays_blocks_nothing(self, api_v3_client, saved):
        body = {'display_role': 'panels', 'network_displays': '[{"port": "x"}]'}
        assert _post_json(api_v3_client, body).status_code == 200
        assert 'displays' not in saved['config']
        # A Pi with panels only gets no new sections from saving its settings.
        body = {'display_role': 'panels', 'network_displays': '[]', 'network_arrangement': 'mirror'}
        assert _post_json(api_v3_client, body).status_code == 200
        assert not {'displays', 'screens'} & set(saved['config'])

    def test_showing_a_picture_and_back(self, api_v3_client, saved):
        body = {'display_role': 'receiver', 'receiver_server': 'srv', 'receiver_port': 4048}
        assert _post_json(api_v3_client, body).status_code == 200
        display = saved['config']['display']
        assert display['receiver'] == {'enabled': True, 'server': 'srv', 'port': 4048}
        assert display['output']['type'] == 'panels'
        assert _post_json(api_v3_client, {'display_role': 'panels'}).status_code == 200
        assert saved['config']['display']['receiver']['enabled'] is False

    @pytest.mark.parametrize('body,named', [
        ({'display_role': 'network'}, 'network display first'),
        ({'display_role': 'network', 'network_displays': [{'address': 'a'}]}, 'width'),
        ({'display_role': 'network', 'network_displays': 'x'}, "can't be read"),
        ({'display_role': 'receiver', 'receiver_server': ' '}, 'server'),
        ({'display_role': 'both'}, 'display_role')])
    def test_what_would_not_work_is_refused(self, api_v3_client, saved, body, named):
        resp = _post_json(api_v3_client, body)
        assert resp.status_code == 400 and named in resp.get_json()['message']
        assert 'config' not in saved

    @pytest.mark.parametrize('receiver,output,role,state', [
        ({}, {}, 'panels', 'off'),
        ({}, {'type': 'network', 'address': 'a'}, 'network', 'waiting'),
        ({'enabled': True, 'server': 's'}, {'type': 'network', 'address': 'a'}, 'receiver', 'waiting'),
        ({'enabled': True}, {'type': 'network', 'address': 'a'}, 'network', 'waiting'),
        ({'enabled': True}, {}, 'unknown', 'problem'),
        ({}, {'type': 'network'}, 'unknown', 'problem')])
    def test_the_status_is_for_what_runs(self, api_v3_client, api_v3_module, monkeypatch,
                                         receiver, output, role, state):
        """The same choice as run.py makes, when both are set."""
        from web_interface.blueprints.api_v3 import misc
        monkeypatch.setattr(misc, 'read_status', dict)
        load = api_v3_module.api_v3.config_manager.load_config
        load.side_effect = lambda: {'display': {'receiver': receiver, 'output': output}}
        data = api_v3_client.get('/api/v3/display/network').get_json()['data']
        assert (data['role'], data['state']) == (role, state)

    def test_panels_here_and_a_network_display(self, api_v3_client, saved):
        body = {'display_role': 'panels_and_network', 'network_displays': [self.A], 'rows': 32,
                'cols': 64, 'chain_length': 2, 'network_arrangement': 'chain'}
        # One wide picture can't be shown double-sided too.
        assert 'double-sided' in _post_json(api_v3_client, body).get_json()['message']
        body = {**body, 'double_sided_enabled': False}
        assert _post_json(api_v3_client, body).status_code == 200
        assert saved['config']['display']['output']['type'] == 'panels_and_network'
        # The panels here still have to be ones the library can drive.
        body = {**body, 'parallel': 3, 'hardware_mapping': 'adafruit-hat'}
        assert _post_json(api_v3_client, body).status_code == 400

    def test_the_device_and_how_text_scrolls(self, api_v3_client, api_v3_module, saved):
        body = {'display_role': 'network', 'network_displays': [{**self.A, 'device': 'pi-zero'}],
                'network_scroll_step': '1'}
        assert _post_json(api_v3_client, body).status_code == 200
        assert saved['config']['display']['output']['scroll_step'] == 1
        assert saved['config']['displays']['shelf']['device'] == 'pi-zero'
        before = copy.deepcopy(saved['config'])
        api_v3_module.api_v3.config_manager.load_config.side_effect = \
            lambda *a, **k: copy.deepcopy(before)
        assert _post_json(api_v3_client, {**body, 'network_scroll_step': ''}).status_code == 200
        output = saved['config']['display']['output']
        assert 'scroll_step' not in output
        assert _post_json(api_v3_client, {**body, 'network_scroll_step': '9'}).status_code == 400

    @pytest.fixture
    def boards(self, api_v3_module, monkeypatch):
        """WLED at 'a' and 'b', side by side; what was asked of them."""
        from web_interface.blueprints.api_v3 import misc
        load = api_v3_module.api_v3.config_manager.load_config
        load.side_effect = lambda: {'display': {
            'output': {'type': 'network', 'address': 'a', 'arrangement': 'side_by_side',
                       'more_displays': [{'address': 'b'}, {'address': 'ours'}]},
            'hardware': {'rows': 32, 'cols': 64, 'chain_length': 6, 'parallel': 1}}}
        monkeypatch.setattr(misc, 'read_status', lambda: {
            'displays': [{'address': 'ours', 'display': {'width': 128}, 'answered_at': time.time()},
                         {'address': 'a', 'display': {'width': 64}, 'answered_at': 1.0}]})
        asked = []

        def look(address, width, height, panels):
            asked.append((address, width, height, tuple(panels)))
            if address == 'b':
                raise misc.wled.WledError('b is off')
            return {'address': address, 'problems': []}
        monkeypatch.setattr(misc.wled, 'look', look)
        monkeypatch.setattr(misc.wled, 'set_up', lambda *args: asked.append(args))
        monkeypatch.setattr(misc.wled, 'set_brightness', lambda *args: asked.append(args))
        return asked

    def test_wled_receiving_the_picture_is_no_warning(self, api_v3_client, boards, monkeypatch):
        """WLED never answers the picture, so what it says of itself counts."""
        from web_interface.blueprints.api_v3 import misc

        def state():
            return api_v3_client.get('/api/v3/display/network').get_json()['data']['state']
        monkeypatch.setattr(misc, '_wled_receiving', {})
        monkeypatch.setattr(misc, 'read_status', lambda: {
            'role': 'network', 'written_at': time.time(), 'displays': [{'address': 'a'}]})
        assert state() == 'waiting'
        for receiving, said in ((True, 'ok'), (False, 'waiting')):
            monkeypatch.setattr(misc.wled, 'look', lambda *_, r=receiving: {'address': 'a', 'receiving': r})
            api_v3_client.get('/api/v3/display/wled')
            assert state() == said

    def test_wled_displays(self, api_v3_client, boards):
        data = api_v3_client.get('/api/v3/display/wled').get_json()['data']
        assert data == {'displays': [{'address': 'a', 'problems': []},
                                     {'address': 'b', 'error': 'b is off'}]}
        assert sorted(boards) == [('a', 128, 32, (64, 32, 2, 1)), ('b', 128, 32, (64, 32, 2, 1))]

    def test_wled_displays_without_a_network_display(self, api_v3_client, api_v3_module):
        api_v3_module.api_v3.config_manager.load_config.side_effect = dict
        assert api_v3_client.get('/api/v3/display/wled').get_json()['data'] == {'displays': []}

    def test_brightness_of_a_network_display(self, api_v3_client, api_v3_module, monkeypatch):
        config = {'displays': {'desk': {'address': 'a', 'width': 64, 'height': 32}},
                  'screens': [{'id': 'main', 'displays': ['desk']}]}
        api_v3_module.api_v3.config_manager.load_config.side_effect = lambda: json.loads(json.dumps(config))
        saved = []
        monkeypatch.setattr(api_v3_module, '_save_config_atomic',
                            lambda _manager, data, create_backup=True: (saved.append(data), (True, None))[1])

        def post(**body):
            return api_v3_client.post('/api/v3/display/network/brightness', json=body).status_code
        assert post(id='desk', brightness=35) == 200
        config['displays']['desk']['brightness'] = 35
        assert saved == [config]
        for body in ({}, {'id': 'gone', 'brightness': 35}, {'id': 'desk'}, {'id': 'desk', 'brightness': 0}):
            assert post(**body) == 400, body
        assert len(saved) == 1

    def test_two_brightnesses_at_once_are_both_saved(self, api_v3_client, api_v3_module, monkeypatch):
        stored = {'displays': {key: {'address': key, 'width': 64, 'height': 32} for key in 'ab'}}
        app, both = api_v3_client.application, threading.Barrier(2)

        def load():
            found = json.loads(json.dumps(stored))
            time.sleep(0.1)  # long enough for the other request to read the same
            return found
        api_v3_module.api_v3.config_manager.load_config.side_effect = load
        monkeypatch.setattr(api_v3_module, '_save_config_atomic',
                            lambda _manager, data, create_backup=True: (stored.update(data), (True, None))[1])

        def post(key, value):
            both.wait()
            app.test_client().post('/api/v3/display/network/brightness', json={'id': key, 'brightness': value})
        threads = [threading.Thread(target=post, args=args) for args in (('a', 40), ('b', 60))]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert [stored['displays'][key].get('brightness') for key in 'ab'] == [40, 60]

    def test_the_save_button_waits_for_a_slider(self, api_v3_client, api_v3_module):
        found = []
        app = api_v3_client.application
        with api_v3_module._changing_config:
            save = threading.Thread(target=lambda: found.append(
                app.test_client().post('/api/v3/config/main', json={}).status_code))
            save.start()
            save.join(0.2)
            assert not found
        save.join(5)
        assert found == [400]

    def test_changing_a_wled_display(self, api_v3_client, boards):
        def post(**body):
            return api_v3_client.post('/api/v3/display/wled', json=body).status_code
        assert post(address='a', action='set_up') == 200
        assert post(address='a', brightness=90) == 200
        assert [args[0] for args in boards] == ['a', 'a'] and boards[1] == ('a', 90)
        # Only what the picture is sent to, and nothing else is asked of it.
        for body in ({'address': '10.0.0.1', 'action': 'set_up'}, {'address': ['a']}, {},
                     {'address': 'a'}, {'address': 'a', 'brightness': 0},
                     {'address': 'a', 'brightness': 256}):
            assert post(**body) == 400, body
        assert len(boards) == 2

    def test_what_wled_refuses_is_said(self, api_v3_client, boards, monkeypatch):
        from web_interface.blueprints.api_v3 import misc

        def refuse(*_args):
            raise misc.wled.WledError('locked with a PIN')
        monkeypatch.setattr(misc.wled, 'set_up', refuse)
        resp = api_v3_client.post('/api/v3/display/wled', json={'address': 'a', 'action': 'set_up'})
        assert (resp.status_code, resp.get_json()['message']) == (409, 'locked with a PIN')

    def test_the_size_a_display_says_it_has(self, api_v3_client, boards, monkeypatch):
        from web_interface.blueprints.api_v3 import misc
        now = time.time()
        monkeypatch.setattr(misc, 'read_status', lambda: {
            'role': 'network', 'written_at': now, 'displays': [
                {'address': 'a', 'port': 4048, 'width': 128, 'height': 32, 'answered_at': now,
                 'display': {'width': 64, 'height': 64}}]})
        data = api_v3_client.get('/api/v3/display/network').get_json()['data']
        assert data['sizes'] == [{'address': 'a', 'port': 4048, 'width': 64, 'height': 64}]

    def test_a_receiver_with_an_unreadable_output_still_has_a_status(self, api_v3_client,
                                                                     api_v3_module):
        api_v3_module.api_v3.config_manager.load_config.side_effect = lambda: {'display': {
            'output': 'network', 'receiver': {'enabled': True, 'server': 's'}}}
        answer = api_v3_client.get('/api/v3/display/network')
        assert (answer.status_code, answer.get_json()['data']['role']) == (200, 'receiver')

    def test_a_sender_can_have_any_layout(self, api_v3_client, saved):
        """A display's layout, whatever this device's own hardware mapping has."""
        layout = {'parallel': 3, 'hardware_mapping': 'adafruit-hat', 'network_displays': [self.A]}
        assert _post_json(api_v3_client, {**layout, 'display_role': 'network'}).status_code == 200
        assert saved['config']['display']['hardware']['parallel'] == 3
        assert _post_json(api_v3_client, {**layout, 'display_role': 'panels'}).status_code == 400

    def test_whole_numbers_in_any_form(self, api_v3_client, saved):
        body = {'display_role': 'network', 'receiver_port': '4048.0',
                'network_displays': [{**self.A, 'port': '4048.0', 'fps': 50.0}]}
        assert _post_json(api_v3_client, body).status_code == 200
        shelf = saved['config']['displays']['shelf']
        assert (shelf['port'], shelf['fps']) == (4048, 50)
        assert saved['config']['display']['receiver']['port'] == 4048
        assert _post_json(api_v3_client, {'receiver_port': '29.97'}).status_code == 400

    def test_other_saves_leave_it_alone(self, api_v3_client, saved):
        assert _post_json(api_v3_client, {'brightness': 40}).status_code == 200
        assert 'output' not in saved['config']['display'] and 'displays' not in saved['config']
