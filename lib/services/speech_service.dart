/// Conditional re-export for SpeechService.
///
/// Web builds use the browser Web Speech API (`speech_service_web.dart`);
/// native iOS/Android/VM builds use `speech_service_io.dart` without pulling
/// `dart:js_interop` into the compile graph.
library;

export 'speech_service_io.dart'
    if (dart.library.js_interop) 'speech_service_web.dart';
