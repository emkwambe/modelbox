-- Example Legacy CU: an INVENTED schema, written by hand for the ModelBox evidence pack.
-- It describes no real institution, and holds no institution's schema or data.
-- It follows the layout pg_dump --schema-only writes; no pg_dump produced it.
--
-- PostgreSQL database dump
--

SET statement_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET client_min_messages = warning;

--
-- Name: member; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.member (
    member_no character varying(12) NOT NULL,
    first_name character varying(60) NOT NULL,
    last_name character varying(60) NOT NULL,
    birth_date date NOT NULL,
    joined_date date NOT NULL,
    home_branch character(4) NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE public.member OWNER TO postgres;

COMMENT ON TABLE public.member IS 'One row for each person who holds a membership.';

COMMENT ON COLUMN public.member.member_no IS 'The number issued when the member joined. Never reused.';

--
-- Name: share_account; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.share_account (
    share_account_no character varying(20) NOT NULL,
    member_no character varying(12) NOT NULL,
    share_type character varying(10) NOT NULL,
    balance numeric(12,2) DEFAULT 0 NOT NULL,
    opened_date date NOT NULL,
    status character varying(10) NOT NULL,
    CONSTRAINT share_account_status_check CHECK (((status)::text = ANY ((ARRAY['open'::character varying, 'dormant'::character varying, 'closed'::character varying])::text[])))
);

ALTER TABLE public.share_account OWNER TO postgres;

COMMENT ON TABLE public.share_account IS 'A savings or checking share held by one member.';

--
-- Name: loan; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.loan (
    loan_no character varying(20) NOT NULL,
    member_no character varying(12) NOT NULL,
    principal_balance numeric(14,2) NOT NULL,
    annual_rate numeric(6,4) NOT NULL,
    originated_date date NOT NULL,
    maturity_date date
);

ALTER TABLE public.loan OWNER TO postgres;

COMMENT ON TABLE public.loan IS 'A loan made to one member.';

ALTER TABLE ONLY public.member
    ADD CONSTRAINT member_pkey PRIMARY KEY (member_no);

ALTER TABLE ONLY public.share_account
    ADD CONSTRAINT share_account_pkey PRIMARY KEY (share_account_no);

ALTER TABLE ONLY public.loan
    ADD CONSTRAINT loan_pkey PRIMARY KEY (loan_no);

ALTER TABLE ONLY public.share_account
    ADD CONSTRAINT share_account_member_no_fkey FOREIGN KEY (member_no) REFERENCES public.member(member_no);

ALTER TABLE ONLY public.loan
    ADD CONSTRAINT loan_member_no_fkey FOREIGN KEY (member_no) REFERENCES public.member(member_no);

--
-- PostgreSQL database dump complete
--
