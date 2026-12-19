# Integrated delivery checks

The first upgrade of a restored v2_assurance database failed before applying the new resource exclusion constraints. Alembic tried to create anonymous SQLAlchemy columns from expression text. The copy contains three bookings, one invoice, three credit movements and two students. The demo was unaffected.

After the constraint fix all three booking IDs became their own session IDs. Invoice, credit ledger and learner counts remained unchanged. Alembic detected an inconsistent provider key constraint name; aligned the mapping with the explicitly named migration.

The first scheduling pass applied practical durations to pre-existing one-hour trial settings, causing trial requests to return 422. Trials retain their configurable duration. A booking test also passed a transport-only refresher flag into the ORM. The first payroll pass blocked instructor attendance. Instructors need clock access while their pay remains based exclusively on approved teaching. The first automation draft interpreted the self-booking deadline as the last possible lesson time, and released reservations three hours after creation. The required release time is exactly three hours before lesson start.
