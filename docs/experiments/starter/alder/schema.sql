create table if not exists users (
    id integer primary key autoincrement,
    name text check(length(name) <= 100),
    email text not null unique check(length(email) <= 255),
    password_hash text not null,
    role text not null default 'member' check(length(role) <= 20),
    created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    deleted_at text
);

create table if not exists teams (
    id integer primary key autoincrement,
    name text not null check(length(name) <= 100),
    created_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    stripe_customer_id text unique,
    stripe_subscription_id text unique,
    stripe_product_id text,
    plan_name text check(length(plan_name) <= 50),
    subscription_status text check(length(subscription_status) <= 20)
);

create table if not exists team_members (
    id integer primary key autoincrement,
    user_id integer not null references users(id),
    team_id integer not null references teams(id),
    role text not null check(length(role) <= 50),
    joined_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

create table if not exists activity_logs (
    id integer primary key autoincrement,
    team_id integer not null references teams(id),
    user_id integer references users(id),
    action text not null,
    timestamp text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    ip_address text check(length(ip_address) <= 45)
);

create table if not exists invitations (
    id integer primary key autoincrement,
    team_id integer not null references teams(id),
    email text not null check(length(email) <= 255),
    role text not null check(length(role) <= 50),
    invited_by integer not null references users(id),
    invited_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    status text not null default 'pending' check(length(status) <= 20)
);

-- Demo infrastructure, separate from the five application tables.
create table if not exists sessions (
    digest text primary key,
    user_id integer not null references users(id),
    expires integer not null
);

create table if not exists local_checkouts (
    id integer primary key autoincrement,
    token text unique not null,
    user_id integer not null references users(id),
    team_id integer not null references teams(id),
    price text not null,
    trial_days integer not null,
    expires integer not null
);

create index if not exists logs_by_user on activity_logs(user_id, timestamp desc);
create index if not exists memberships on team_members(user_id);
