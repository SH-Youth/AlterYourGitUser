#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
使用 git-filter-repo 修改本地仓库提交记录中的用户名和邮箱。
支持指定多组 旧用户名/邮箱 → 新用户名/邮箱 的替换规则。
修改完成后由用户手动执行 git push --force 推送到远程。
"""

import os
import subprocess
import sys

# ============================================================
# 替换规则：每条规则包含旧信息和新信息
# old_name / old_email 用于匹配提交记录（任一匹配即替换）
# new_name / new_email 为替换后的值
# ============================================================
REPLACE_RULES = [
    {
        "old_name": "OldName",
        "old_email": "old@example.com",
        "new_name": "NewName",
        "new_email": "new@example.com",
    },
    # 可继续添加更多规则:
    # {
    #     "old_name": "AnotherOldName",
    #     "old_email": "another@example.com",
    #     "new_name": "NewName",
    #     "new_email": "new@example.com",
    # },
]

# 仓库列表文件，每行一个本地仓库路径
REPOS_FILE = "repos.txt"


# ============================================================
# 工具函数
# ============================================================

def run_command(cmd, cwd=None, timeout=300):
    """执行命令并返回 (成功与否, 输出/错误信息)"""
    print(f"  > {' '.join(cmd)}")
    try:
        result = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout
        )
        if result.returncode != 0:
            print(f"  [失败] 退出码 {result.returncode}")
            if result.stderr:
                print(f"  stderr: {result.stderr.strip()}")
            return False, result.stderr
        return True, result.stdout
    except subprocess.TimeoutExpired:
        print(f"  [超时] {timeout}秒")
        return False, "超时"
    except Exception as e:
        print(f"  [异常] {e}")
        return False, str(e)


def check_dependencies():
    """检查 git 和 git-filter-repo 是否可用"""
    ok = True
    for cmd, label in [
        (["git", "--version"], "git"),
        (["git", "filter-repo", "--version"], "git-filter-repo"),
    ]:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0:
                print(f"  ✔ {label}: {r.stdout.strip()}")
            else:
                print(f"  ✘ {label} 不可用")
                ok = False
        except FileNotFoundError:
            print(f"  ✘ {label} 未安装")
            ok = False
    return ok


def build_callback_script():
    """根据 REPLACE_RULES 生成 git-filter-repo 的 --commit-callback 脚本"""
    lines = []
    for i, rule in enumerate(REPLACE_RULES):
        old_name = rule["old_name"]
        old_email = rule["old_email"]
        new_name = rule["new_name"]
        new_email = rule["new_email"]

        keyword = "if" if i == 0 else "elif"
        lines.append(
            f'{keyword} commit.author_name == b"{old_name}" '
            f'or commit.author_email == b"{old_email}":'
        )
        lines.append(f'    commit.author_name = b"{new_name}"')
        lines.append(f'    commit.author_email = b"{new_email}"')
        lines.append(f'    commit.committer_name = b"{new_name}"')
        lines.append(f'    commit.committer_email = b"{new_email}"')

    return "\n".join(lines)


def build_tag_callback_script():
    """根据 REPLACE_RULES 生成 git-filter-repo 的 --tag-callback 脚本，
    用于改写 annotated tag 中的 tagger 名称和邮箱"""
    lines = []
    for i, rule in enumerate(REPLACE_RULES):
        old_name = rule["old_name"]
        old_email = rule["old_email"]
        new_name = rule["new_name"]
        new_email = rule["new_email"]

        keyword = "if" if i == 0 else "elif"
        lines.append(
            f'{keyword} tag.tagger_name == b"{old_name}" '
            f'or tag.tagger_email == b"{old_email}":'
        )
        lines.append(f'    tag.tagger_name = b"{new_name}"')
        lines.append(f'    tag.tagger_email = b"{new_email}"')

    return "\n".join(lines)


def get_remote_url(repo_path):
    """获取仓库的 origin 远程 URL"""
    ok, out = run_command(["git", "remote", "get-url", "origin"], cwd=repo_path)
    if ok:
        return out.strip()
    return None


def load_repositories():
    """从文件加载本地仓库路径列表"""
    if not os.path.isfile(REPOS_FILE):
        print(f"错误：仓库列表文件 '{REPOS_FILE}' 不存在")
        return None

    with open(REPOS_FILE, "r", encoding="utf-8") as f:
        repos = [
            line.strip()
            for line in f
            if line.strip() and not line.strip().startswith("#")
        ]

    if not repos:
        print(f"错误：'{REPOS_FILE}' 中没有有效的仓库路径")
        return None

    # 验证路径存在且是 git 仓库
    valid = []
    for path in repos:
        abs_path = os.path.abspath(path)
        if not os.path.isdir(abs_path):
            print(f"  警告：路径不存在，跳过: {abs_path}")
            continue
        git_dir = os.path.join(abs_path, ".git")
        if not os.path.isdir(git_dir):
            print(f"  警告：不是 Git 仓库，跳过: {abs_path}")
            continue
        valid.append(abs_path)

    if not valid:
        print("错误：没有有效的本地 Git 仓库")
        return None

    print(f"已加载 {len(valid)} 个本地仓库")
    return valid


# ============================================================
# 核心处理
# ============================================================

def process_repo(repo_path):
    """处理单个本地仓库：记录远程 → filter-repo → 恢复远程"""
    print(f"\n{'=' * 60}")
    print(f"仓库: {repo_path}")
    print(f"{'=' * 60}")

    try:
        # 1. 记录当前 origin URL（filter-repo 会删除远程）
        print("\n[1/3] 记录远程地址...")
        origin_url = get_remote_url(repo_path)
        if origin_url:
            print(f"  origin = {origin_url}")
        else:
            print("  未配置 origin 远程（跳过恢复远程步骤）")

        # 2. 执行 filter-repo（同时改写 commit 和 annotated tag）
        print("\n[2/3] 修改提交记录和标签...")
        callback = build_callback_script()
        tag_callback = build_tag_callback_script()
        print(f"  commit 回调脚本:\n{callback}")
        print(f"  tag 回调脚本:\n{tag_callback}")

        ok, err = run_command(
            ["git", "filter-repo", "--force",
             "--commit-callback", callback,
             "--tag-callback", tag_callback],
            cwd=repo_path,
            timeout=1800,
        )
        if not ok:
            print(f"filter-repo 失败: {err}")
            return False

        # 3. 恢复 origin 远程
        if origin_url:
            print("\n[3/3] 恢复远程地址...")
            ok, err = run_command(
                ["git", "remote", "add", "origin", origin_url], cwd=repo_path
            )
            if not ok:
                print(f"  恢复远程失败: {err}")
                print(f"  请手动执行: git remote add origin {origin_url}")
        else:
            print("\n[3/3] 无需恢复远程")

        print("\n✅ 本地提交记录修改完成")
        print(f"  请手动推送: cd {repo_path} && git push --force --all && git push --force --tags")
        return True

    except Exception as e:
        print(f"未预期错误: {e}")
        return False


# ============================================================
# 主入口
# ============================================================

def main():
    print("=" * 60)
    print("  Git 提交记录 用户名/邮箱 批量替换工具")
    print("  (基于 git-filter-repo)")
    print("=" * 60)

    # 检查依赖
    print("\n检查依赖...")
    if not check_dependencies():
        print("请先安装缺少的依赖")
        sys.exit(1)

    # 校验替换规则
    if not REPLACE_RULES:
        print("错误：REPLACE_RULES 为空，请配置替换规则")
        sys.exit(1)

    # 显示替换规则
    print(f"\n替换规则 ({len(REPLACE_RULES)} 条):")
    for i, rule in enumerate(REPLACE_RULES, 1):
        print(f"  [{i}] {rule['old_name']} <{rule['old_email']}>"
              f"  →  {rule['new_name']} <{rule['new_email']}>")

    # 加载仓库
    repos = load_repositories()
    if repos is None:
        sys.exit(1)

    print(f"\n即将处理 {len(repos)} 个本地仓库...")
    print("注意: 修改完成后需要手动执行 git push --force 推送到远程\n")

    # 逐个处理
    success = 0
    failed = 0
    for i, path in enumerate(repos, 1):
        print(f"\n进度: [{i}/{len(repos)}]")
        if process_repo(path):
            success += 1
        else:
            failed += 1
            print(f"❌ 失败: {path}")

    # 汇总
    print(f"\n{'=' * 60}")
    print(f"  全部完成  成功: {success}  失败: {failed}  总计: {len(repos)}")
    print(f"{'=' * 60}")

    if success > 0:
        print("\n请对每个仓库手动执行强制推送:")
        print("  git push --force --all")
        print("  git push --force --tags")

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n用户中断")
        sys.exit(1)
