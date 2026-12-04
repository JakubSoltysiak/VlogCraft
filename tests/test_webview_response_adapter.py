import ast
from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import MethodType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import webview_response_adapter as adapter


class Event:
    def __init__(self):
        self.handlers = []

    def __len__(self):
        return len(self.handlers)

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def set(self, *args):
        for handler in self.handlers:
            handler(*args)


class WebViewResponseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package, cls.adapted = adapter.installed_edge_source()
        cls.edge = cls.package/adapter.EDGE_SOURCE
        cls.original = cls.edge.read_bytes()

    def test_adapter_only_changes_response_subscription_and_checks_its_pin(self):
        original = self.original.replace(b'\r\n', b'\n')
        before, after = original.split(adapter.ORIGINAL)
        self.assertTrue(self.adapted.startswith(before) and self.adapted.endswith(after))
        self.assertEqual(adapter.adapt_edge_source(original.replace(b'\n', b'\r\n'), adapter.VERSION), self.adapted)
        with self.assertRaisesRegex(ValueError, 'pinned adapter input'):
            adapter.adapt_edge_source(original, 'new version')
        with self.assertRaisesRegex(ValueError, 'pinned adapter input'):
            adapter.adapt_edge_source(original+b'\n', adapter.VERSION)

    def test_source_overlay_uses_only_adapted_python_and_restores_the_original_path(self):
        with self.assertRaisesRegex(RuntimeError, 'fixture startup failed'):
            with adapter.source_edge_overlay() as reason:
                self.assertIsNone(reason)
                selected = Path(find_spec(adapter.EDGE_MODULE).origin)
                self.assertNotEqual(selected, self.edge)
                self.assertEqual(selected.read_bytes(), self.adapted)
                self.assertEqual(list(selected.parent.iterdir()), [selected])
                raise RuntimeError('fixture startup failed')
        self.assertEqual(Path(find_spec(adapter.EDGE_MODULE).origin), self.edge)
        self.assertFalse(selected.exists())
        self.assertEqual(self.edge.read_bytes(), self.original)

    def test_mismatch_and_preloaded_backend_leave_the_dependency_intact(self):
        with patch.object(adapter, 'installed_edge_source', side_effect=ValueError('bad pin')):
            with adapter.source_edge_overlay() as reason:
                self.assertIn('pinned Edge wrapper', reason)
                self.assertEqual(Path(find_spec(adapter.EDGE_MODULE).origin), self.edge)
        with patch.dict(sys.modules, {adapter.EDGE_MODULE: Mock()}) as modules:
            loaded = modules[adapter.EDGE_MODULE]
            with adapter.source_edge_overlay() as reason:
                self.assertIn('loaded before Studio', reason)
                self.assertIs(sys.modules[adapter.EDGE_MODULE], loaded)
        self.assertEqual(self.edge.read_bytes(), self.original)

    def test_build_overlay_keeps_other_package_files_and_original_installation(self):
        with TemporaryDirectory() as temporary:
            overlay = Path(temporary)
            adapter.stage_build_package(overlay)
            self.assertEqual((overlay/'webview'/adapter.EDGE_SOURCE).read_bytes(), self.adapted)
            for name in ('__init__.py', 'platforms/winforms.py', 'lib/Microsoft.Web.WebView2.Core.dll'):
                self.assertEqual((overlay/'webview'/name).read_bytes(), (self.package/name).read_bytes())
        self.assertEqual(self.edge.read_bytes(), self.original)

    def test_unmarked_early_and_explicit_late_consumers_keep_the_same_event(self):
        edge = next(node for node in ast.parse(self.adapted).body if isinstance(node, ast.ClassDef)
                    and node.name == 'EdgeChrome')
        methods = [node for node in edge.body if isinstance(node, ast.FunctionDef)
                   and node.name in ('on_webview_ready','on_web_resource_response')]
        scope = {'_state':{'ssl':False, 'debug':False, 'user_agent':None, 'private_mode':False},
                 'webview_settings':{'IGNORE_SSL_ERRORS':False},
                 'CoreWebView2WebResourceContext':SimpleNamespace(All='all'), 'Response':Mock()}
        exec(compile(ast.Module(body=methods,type_ignores=[]), '<adapted Edge methods>', 'exec'), scope)

        def initialize(window):
            core = SimpleNamespace(SourceChanged=Event(), NewWindowRequested=Event(), WebResourceResponseReceived=Event(),
                                   WebResourceRequested=Event(), DownloadStarting=Event(), Settings=SimpleNamespace(),
                                   AddWebResourceRequestedFilter=Mock())
            control = SimpleNamespace(CoreWebView2=core)
            browser = SimpleNamespace(webview=control,pywebview_window=window, on_source_changed=Mock(),
                                      on_new_window_request=Mock(), on_web_resource_request=Mock(),
                                      on_download_starting=Mock(), load_url=Mock())
            browser.on_web_resource_response = MethodType(scope['on_web_resource_response'],browser)
            scope['on_webview_ready'](browser, control, SimpleNamespace(IsSuccess=True))
            core.AddWebResourceRequestedFilter.assert_called_once_with('*','all')
            self.assertEqual(core.WebResourceRequested.handlers,[browser.on_web_resource_request])
            browser.load_url.assert_called_once_with(window.real_url)
            self.assertEqual(getattr(browser,adapter.SUBSCRIPTION_WITNESS), bool(core.WebResourceResponseReceived.handlers))
            return core.WebResourceResponseReceived

        for mode, expected in (('ordinary',True), ('studio',False), ('early',True), ('late',True)):
            with self.subTest(mode=mode):
                responses = Event()
                consumer = Mock()
                window = SimpleNamespace(events=SimpleNamespace(response_received=responses),real_url='http://127.0.0.1/')
                if mode != 'ordinary':
                    adapter.configure_window(window,observe_web_responses=mode=='late')
                if mode == 'early':
                    responses += consumer
                registered = initialize(window)
                self.assertEqual(bool(len(registered)), expected)
                if mode=='late':
                    responses += consumer
                if mode in ('early','late'):
                    registered.set(None,SimpleNamespace(Request=SimpleNamespace(Uri=window.real_url),
                        Response=SimpleNamespace(Headers=SimpleNamespace(GetEnumerator=lambda:[]),StatusCode=206)))
                    consumer.assert_called_once_with(scope['Response'].return_value)
                self.assertEqual(bool(len(initialize(window))), expected)
