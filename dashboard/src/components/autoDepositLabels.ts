export const AUTO_DEPOSIT_SKIP_REASON_LABELS: Record<string, string> = {
  auto_bound_false: 'Manual bind (not auto-bound)',
  venmo_goods_and_services: 'Venmo Goods & Services',
  refund_required: 'Refund required',
  no_recent_deposit_command: 'No /deposit in last 10 min',
  recent_add_command: '/add in last 10 min',
  manual_add_already_credited: 'Already /added (same amount, unmatched)',
  auto_deposit_on_payment_disabled: 'E2E toggle off',
  no_player_id_in_title: 'No player ID in group title',
  missing_club_or_chat: 'Missing club or chat',
  chip_add_failed: 'ClubGG chip-add failed',
}
