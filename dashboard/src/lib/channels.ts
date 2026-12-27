// Display names only. Telegram conversations and historical carrier SMS have separate channel IDs.
export const channelLabels: Record<string, string> = {
  sms: 'Twilio SMS', telegram: 'SMS (via Telegram)', api: 'HTTP API', call: 'Twilio Voice',
};
