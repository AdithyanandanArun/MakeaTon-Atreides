# Temporary authentication delivery

Not implemented or tested. The existing invitation flow creates an account linked to the student profile; authenticated endpoints share `current_user` in `app/api/dependencies.py`. A temporary credential implementation must enforce its expiry and password-change restriction there (including the password-change exception), revoke sessions when changed, and retain invitation behavior. No database was accessed.
