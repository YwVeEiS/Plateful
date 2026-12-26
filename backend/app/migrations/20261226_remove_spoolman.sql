-- Spoolman integration removed: its setting, the spools Plateful created and manual spool assignments per printer.
-- spool_usage stays (usage and costs per job for the statistics); its spool_id and booked columns are no longer filled.
DELETE FROM app_settings WHERE key = 'spoolman_url';
DROP TABLE IF EXISTS spool_meta;
UPDATE printers SET settings = json_remove(settings, '$.spools')
WHERE json_valid(settings) AND json_type(settings, '$.spools') IS NOT NULL;
