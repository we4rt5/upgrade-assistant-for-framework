SELECT format('CREATE ROLE %I LOGIN', 'framework_grafana')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'framework_grafana')
\gexec
ALTER ROLE framework_grafana PASSWORD :'grafana_password';
GRANT CONNECT ON DATABASE framework TO framework_grafana;
GRANT USAGE ON SCHEMA public TO framework_grafana;
GRANT SELECT ON monitoring_requests TO framework_grafana;
