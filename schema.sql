-- 警告：此文件供 `flask init-db` 创建全新数据库，会先删除全部业务表。
-- 线上旧数据库的兼容升级由 app.py 中幂等的 ensure_* 函数负责。
-- 日期时间统一保存为 `YYYY-MM-DD HH:MM:SS` 文本；应用连接会启用 SQLite 外键约束。

-- 删除顺序与外键依赖相反，便于未来启用 PRAGMA foreign_keys 后仍可重建。
drop table if exists penalties;
drop table if exists match_entries;
drop table if exists matches;
drop table if exists board_likes;
drop table if exists board_comments;
drop table if exists board_posts;
drop table if exists board_deletions;
drop table if exists meetup_signups;
drop table if exists meetups;
drop table if exists announcements;
drop table if exists transactions;
drop table if exists app_migrations;
drop table if exists rule_versions;
drop table if exists season_honours;
drop table if exists season_titles;
drop table if exists seasons;
drop table if exists invite_codes;
drop table if exists users;

-- 身份、登录与一次性迁移记录
create table users (
  id integer primary key autoincrement,
  display_name text not null,
  email text not null unique,
  password_hash text not null,
  role text not null check (role in ('super_admin', 'referee', 'user')),
  created_at text not null,
  is_deleted integer not null default 0,
  deleted_at text,
  avatar text,
  avatar_upload text,
  preferences_json text not null default '{}'
);

-- 社群内容与活动报名
create table announcements (
  id integer primary key autoincrement,
  title text not null,
  content text not null,
  author_id integer not null,
  created_at text not null,
  updated_at text not null,
  foreign key (author_id) references users(id)
);

-- 俱乐部记账：收入与支出。金额以元存储（real），软删除用于防误删与审计。
create table transactions (
  id integer primary key autoincrement,
  kind text not null check (kind in ('income', 'expense')),
  category text not null,
  description text not null,
  amount real not null check (amount > 0),
  user_id integer,
  recorded_by integer not null,
  occurred_at text not null,
  recorded_at text not null,
  deleted_at text,
  foreign key (user_id) references users(id),
  foreign key (recorded_by) references users(id)
);

create table meetups (
  id integer primary key autoincrement,
  meetup_at text not null,
  signup_deadline text not null,
  venue text not null default 'UPC · 8 Gillingham Street, QLD 4102',
  title text,
  capacity integer,
  note text,
  archived_at text,
  archived_by integer,
  created_by integer not null,
  created_at text not null,
  updated_at text not null,
  foreign key (created_by) references users(id)
);

create table meetup_signups (
  id integer primary key autoincrement,
  meetup_id integer not null,
  user_id integer not null,
  -- 预计到达时间；历史报名没有记录时保持 NULL，页面显示「未填写」。
  arrival text check (arrival in ('before_start', 'by_14', 'by_15', 'by_16')),
  created_at text not null,
  unique (meetup_id, user_id),
  foreign key (meetup_id) references meetups(id),
  foreign key (user_id) references users(id)
);

-- 留言板：玩家分享近期和到的大牌。图片仅保留一个月（expires_at），
-- 到期由 board_service.cleanup_expired_posts 物理删除；管理端删除用软删除保留审计。
create table board_posts (
  id integer primary key autoincrement,
  user_id integer not null,
  caption text,
  image text not null,
  image_width integer,
  image_height integer,
  created_at text not null,
  updated_at text not null,
  expires_at text not null,
  deleted_at text,
  deleted_by integer,
  foreign key (user_id) references users(id),
  foreign key (deleted_by) references users(id)
);

create table board_comments (
  id integer primary key autoincrement,
  post_id integer not null,
  user_id integer not null,
  content text not null,
  created_at text not null,
  deleted_at text,
  deleted_by integer,
  foreign key (post_id) references board_posts(id),
  foreign key (user_id) references users(id),
  foreign key (deleted_by) references users(id)
);

create table board_likes (
  id integer primary key autoincrement,
  post_id integer not null,
  user_id integer not null,
  created_at text not null,
  unique (post_id, user_id),
  foreign key (post_id) references board_posts(id),
  foreign key (user_id) references users(id)
);

-- 删除审计：内容本身是真删除，这里只保留编号与时间，便于追溯是谁删了哪一条。
create table board_deletions (
  id integer primary key autoincrement,
  post_id integer,
  comment_id integer,
  author_id integer,
  actor_id integer,
  action text not null,
  deleted_at text not null
);

create table app_migrations (
  name text primary key,
  applied_at text not null
);

-- 邀请码通过 used_by/used_at 保留使用审计，不会在使用后删除。
create table invite_codes (
  id integer primary key autoincrement,
  code text not null unique,
  role text not null check (role in ('referee', 'user')),
  created_by integer,
  used_by integer,
  created_at text not null,
  used_at text,
  foreign key (created_by) references users(id),
  foreign key (used_by) references users(id)
);

-- 赛季规则以 JSON 快照保存；rule_versions 记录每次管理端保存后的版本链。
create table seasons (
  id integer primary key autoincrement,
  name text not null,
  status text not null check (status in ('draft', 'active', 'archived')),
  start_date text not null,
  rules_json text not null,
  version integer not null default 1,
  created_at text not null,
  updated_at text not null
);

create table rule_versions (
  id integer primary key autoincrement,
  season_id integer not null,
  rules_json text not null,
  changed_by integer not null,
  changed_at text not null,
  foreign key (season_id) references seasons(id),
  foreign key (changed_by) references users(id)
);

-- 荣誉墙的杯赛胜者只由超级管理员录入；最高打点与击飞次数从比赛记录计算。
-- 单独建表，避免把展示状态写进规则快照，也避免赛季归档后丢失获奖记录。
create table season_honours (
  season_id integer primary key,
  champion_user_id integer,
  yakitori_user_id integer,
  updated_by integer not null,
  updated_at text not null,
  foreign key (season_id) references seasons(id),
  foreign key (champion_user_id) references users(id),
  foreign key (yakitori_user_id) references users(id),
  foreign key (updated_by) references users(id)
);

-- 赛季称号：每个玩家每季最多一个称号，由超级管理员在用户管理里授予。
-- 记录按赛季保存；主页/排行榜只读取当前赛季，换季即自动清空展示。
create table season_titles (
  season_id integer not null,
  user_id integer not null,
  title_key text not null,
  -- 仅 title_key = 'custom' 时有值，其余称号的文案由程序里的固定目录提供。
  custom_label text,
  awarded_by integer not null,
  awarded_at text not null,
  primary key (season_id, user_id),
  foreign key (season_id) references seasons(id),
  foreign key (user_id) references users(id),
  foreign key (awarded_by) references users(id)
);

-- 比赛主记录与四位玩家的结算明细。placement 用 real 支持并列时的 1.5/2.5/3.5。
create table matches (
  id integer primary key autoincrement,
  season_id integer not null,
  referee_id integer,
  played_at text not null,
  table_name text,
  memo text,
  created_at text not null,
  foreign key (season_id) references seasons(id),
  foreign key (referee_id) references users(id)
);

create table match_entries (
  id integer primary key autoincrement,
  match_id integer not null,
  user_id integer not null,
  final_score integer not null,
  placement real not null,
  rank_points real not null,
  penalty_points integer not null default 0,
  -- 四家初始坐次；历史数据没有记录时保持 NULL，统计时单独归为「未记录」。
  seat text check (seat in ('east', 'south', 'west', 'north')),
  foreign key (match_id) references matches(id),
  foreign key (user_id) references users(id)
);

-- 同一场里一个座位只能坐一个人；NULL 表示该场未记录座位，不受唯一约束限制。
create unique index ux_match_entries_seat on match_entries(match_id, seat) where seat is not null;

-- 罚则独立存档便于审计，同时 penalty_points 会写入 match_entries 并计入 rank_points。
create table penalties (
  id integer primary key autoincrement,
  match_id integer not null,
  season_id integer not null,
  user_id integer not null,
  penalty_type text not null,
  points integer not null,
  reason text not null,
  created_by integer not null,
  created_at text not null,
  foreign key (match_id) references matches(id),
  foreign key (season_id) references seasons(id),
  foreign key (user_id) references users(id),
  foreign key (created_by) references users(id)
);
