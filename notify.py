# -*- coding: utf-8 -*-
from __future__ import annotations

class Notifier:
    def __init__(self, app_name: str):
        self.app_name = app_name
        self._tray = None
        self._use_winrt = False
        try:
            from winrt.windows.ui.notifications import ToastNotificationManager, ToastNotification
            from winrt.windows.data.xml.dom import XmlDocument
            self._ToastNotificationManager = ToastNotificationManager
            self._ToastNotification = ToastNotification
            self._XmlDocument = XmlDocument
            self._use_winrt = True
        except Exception:
            self._use_winrt = False

    def set_tray(self, tray):
        self._tray = tray

    def notify(self, title: str, body: str):
        if self._use_winrt:
            try:
                xml = f"""                <toast>
                  <visual>
                    <binding template="ToastGeneric">
                      <text>{title}</text>
                      <text>{body}</text>
                    </binding>
                  </visual>
                </toast>
                """
                doc = self._XmlDocument()
                doc.load_xml(xml)
                notifier = self._ToastNotificationManager.create_toast_notifier(self.app_name)
                notifier.show(self._ToastNotification(doc))
                return
            except Exception:
                pass
        if self._tray:
            self._tray.showMessage(title, body)
