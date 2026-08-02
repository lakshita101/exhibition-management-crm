-- Demo lead records for the Module 2 sales dashboard.
-- Each statement is idempotent: it only inserts a record if the email is absent.
INSERT INTO leads (company_name, contact_person, email, phone, status, exhibition, assigned_to, created_at)
SELECT 'Northstar Retail', 'Ava Patel', 'ava.patel@northstar.example', '+1-415-555-0101', 'New', 'Spring Expo 2026', 6, '2026-07-29 09:15:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'ava.patel@northstar.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'BluePeak Solutions', 'Liam Chen', 'liam.chen@bluepeak.example', '+1-415-555-0102', 'New', 6, '2026-07-28 11:30:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'liam.chen@bluepeak.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Cedar & Co', 'Sofia Martin', 'sofia.martin@cedar.example', '+1-415-555-0103', 'New', 3, '2026-07-27 14:20:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'sofia.martin@cedar.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Vertex Labs', 'Noah Williams', 'noah.williams@vertex.example', '+1-415-555-0104', 'New', 6, '2026-07-25 10:00:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'noah.williams@vertex.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Evergreen Systems', 'Mia Johnson', 'mia.johnson@evergreen.example', '+1-415-555-0105', 'New', 3, '2026-07-22 15:45:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'mia.johnson@evergreen.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Atlas Partners', 'Ethan Brown', 'ethan.brown@atlas.example', '+1-415-555-0106', 'Active', 3, '2026-07-20 09:00:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'ethan.brown@atlas.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Orbit Media', 'Olivia Davis', 'olivia.davis@orbit.example', '+1-415-555-0107', 'Active', 6, '2026-07-18 13:10:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'olivia.davis@orbit.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Harbor Logistics', 'Lucas Moore', 'lucas.moore@harbor.example', '+1-415-555-0108', 'Active', 3, '2026-07-16 16:25:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'lucas.moore@harbor.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'BrightPath Education', 'Emma Taylor', 'emma.taylor@brightpath.example', '+1-415-555-0109', 'Active', 6, '2026-07-14 10:40:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'emma.taylor@brightpath.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Summit Health', 'James Anderson', 'james.anderson@summit.example', '+1-415-555-0110', 'Active', 3, '2026-07-12 12:05:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'james.anderson@summit.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'SignalWorks', 'Isabella Thomas', 'isabella.thomas@signalworks.example', '+1-415-555-0111', 'Active', 6, '2026-07-10 09:35:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'isabella.thomas@signalworks.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Pioneer Foods', 'Benjamin White', 'benjamin.white@pioneer.example', '+1-415-555-0112', 'Active', 3, '2026-07-08 14:50:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'benjamin.white@pioneer.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Lumen Interiors', 'Charlotte Harris', 'charlotte.harris@lumen.example', '+1-415-555-0113', 'Active', 6, '2026-07-06 11:20:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'charlotte.harris@lumen.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Mosaic Commerce', 'Henry Clark', 'henry.clark@mosaic.example', '+1-415-555-0114', 'Active', 3, '2026-07-04 15:10:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'henry.clark@mosaic.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Greenfield Energy', 'Amelia Lewis', 'amelia.lewis@greenfield.example', '+1-415-555-0115', 'Active', 6, '2026-07-02 10:30:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'amelia.lewis@greenfield.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Sterling Finance', 'Daniel Walker', 'daniel.walker@sterling.example', '+1-415-555-0116', 'Converted', 3, '2026-06-29 09:40:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'daniel.walker@sterling.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Willow Hospitality', 'Harper Hall', 'harper.hall@willow.example', '+1-415-555-0117', 'Converted', 6, '2026-06-25 13:00:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'harper.hall@willow.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Cobalt Manufacturing', 'Michael Allen', 'michael.allen@cobalt.example', '+1-415-555-0118', 'Converted', 3, '2026-06-21 16:15:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'michael.allen@cobalt.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Aurora Events', 'Evelyn Young', 'evelyn.young@aurora.example', '+1-415-555-0119', 'Converted', 6, '2026-06-17 10:05:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'evelyn.young@aurora.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Horizon Analytics', 'Alexander King', 'alexander.king@horizon.example', '+1-415-555-0120', 'Converted', 3, '2026-06-13 14:35:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'alexander.king@horizon.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Oakline Properties', 'Ella Wright', 'ella.wright@oakline.example', '+1-415-555-0121', 'Converted', 6, '2026-06-09 11:55:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'ella.wright@oakline.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Pulse Digital', 'Matthew Lopez', 'matthew.lopez@pulse.example', '+1-415-555-0122', 'Converted', 3, '2026-06-05 09:25:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'matthew.lopez@pulse.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'TrueNorth Travel', 'Abigail Hill', 'abigail.hill@truenorth.example', '+1-415-555-0123', 'Lost', 6, '2026-06-01 15:20:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'abigail.hill@truenorth.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'MetroBuild Group', 'David Scott', 'david.scott@metrobuild.example', '+1-415-555-0124', 'Lost', 3, '2026-05-28 10:10:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'david.scott@metrobuild.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Solstice Apparel', 'Grace Green', 'grace.green@solstice.example', '+1-415-555-0125', 'Lost', 6, '2026-05-24 13:45:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'grace.green@solstice.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Riverview Bank', 'Samuel Baker', 'samuel.baker@riverview.example', '+1-415-555-0126', 'Lost', 3, '2026-05-20 16:00:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'samuel.baker@riverview.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Nimbus Software', 'Victoria Adams', 'victoria.adams@nimbus.example', '+1-415-555-0127', 'Lost', 6, '2026-05-16 11:10:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'victoria.adams@nimbus.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Redwood Construction', 'Joseph Nelson', 'joseph.nelson@redwood.example', '+1-415-555-0128', 'Lost', 3, '2026-05-12 09:50:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'joseph.nelson@redwood.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Kindred Wellness', 'Chloe Carter', 'chloe.carter@kindred.example', '+1-415-555-0129', 'Lost', 6, '2026-05-08 14:15:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'chloe.carter@kindred.example');
INSERT INTO leads (company_name, contact_person, email, phone, status, assigned_to, created_at)
SELECT 'Meridian Freight', 'Andrew Mitchell', 'andrew.mitchell@meridian.example', '+1-415-555-0130', 'Lost', 3, '2026-05-04 12:30:00'
WHERE NOT EXISTS (SELECT 1 FROM leads WHERE email = 'andrew.mitchell@meridian.example');

-- Backfill exhibition values for records inserted by earlier versions of this seed.
UPDATE leads
SET exhibition = CASE
    WHEN id <= 10 THEN 'Spring Expo 2026'
    WHEN id <= 20 THEN 'Tech Connect 2026'
    ELSE 'Design Week 2026'
END
WHERE exhibition IS NULL;
