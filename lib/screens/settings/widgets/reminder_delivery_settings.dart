import 'package:flutter/material.dart';

import '../../../services/notification_service.dart';
import 'settings_section.dart';
import 'settings_tile.dart';

/// Local reminder notification settings (works offline & free on iOS sideloading).
class ReminderDeliverySettings extends StatefulWidget {
  const ReminderDeliverySettings({super.key});

  @override
  State<ReminderDeliverySettings> createState() =>
      _ReminderDeliverySettingsState();
}

class _ReminderDeliverySettingsState extends State<ReminderDeliverySettings> {
  final _notifications = NotificationService.instance;
  bool _busy = false;

  Future<void> _toggle() async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      String msg;
      if (_notifications.notificationsEnabled) {
        await _notifications.disablePush();
        msg = 'Lokale Erinnerungen deaktiviert.';
      } else {
        final res = await _notifications.enablePush();
        msg = res.ok
            ? 'Lokale Erinnerungen aktiviert.'
            : (res.error ?? 'Konnte nicht aktiviert werden.');
      }
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(msg)),
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final supported = _notifications.isSupported;
    final enabled = _notifications.notificationsEnabled;

    return SettingsSection(
      title: 'ERINNERUNGEN',
      items: [
        const SettingsTile(
          icon: Icons.schedule_rounded,
          label: 'In der App',
          value: 'Auf dem Dashboard',
        ),
        SettingsTile(
          icon: Icons.notifications_outlined,
          label: 'Geräte-Benachrichtigungen',
          value: !supported
              ? 'Nur auf iOS / Browser'
              : (enabled ? 'Aktiv' : 'Aus'),
          onTap: supported ? _toggle : null,
        ),
      ],
    );
  }
}
