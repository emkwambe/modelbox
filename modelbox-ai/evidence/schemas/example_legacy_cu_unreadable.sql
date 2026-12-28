-- Example Legacy CU, an extract: an INVENTED schema, written by hand for the ModelBox evidence pack.
-- It describes no real institution, and holds no institution's schema or data.
-- The second statement is broken on purpose. The import must name it, by line.

CREATE TABLE public.branch (
    branch_code character(4) NOT NULL PRIMARY KEY,
    branch_name character varying(60) NOT NULL
);

CREATE TABLE public.teller_drawer (
    drawer_no integer NOT NULL PRIMARY KEY,
    branch_code character(4) NOT NULL,,
    counted_at timestamp with time zone
;
