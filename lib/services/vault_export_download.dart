/// Conditional export for ZIP download delivery (web Blob vs native/VM).
library;

export 'vault_export_download_io.dart'
    if (dart.library.js_interop) 'vault_export_download_web.dart';
