# 릴리즈 절차

`release/X.Y` 브랜치의 커밋에 `vX.Y.Z` 태그를 달아 push 하면 GitHub Actions 의 [Release](https://github.com/youngdaragon/local-ocr-translate/actions/workflows/release.yml) 워크플로가 Windows 설치 파일, deb, AppImage 를 빌드해 **초안** 릴리즈에 올립니다. 초안은 저장소에 쓸 수 있는 사람에게만 보이며, 공개는 사람이 직접 합니다.

다음 중 하나라도 해당하면 릴리즈를 만들지 않고 멈춥니다.

- 태그 커밋이 같은 번호의 release 브랜치에 없음 (`v0.5.2` 는 `release/0.5` 에 있어야 함)
- 태그 번호가 앱 안의 버전과 다르거나, 앱 안의 버전끼리 다름
- Windows 나 Linux 의 빌드 또는 시험이 실패함

아래 명령은 0.6.0 과 0.6.1 을 예로 듭니다. `origin` 은 이 저장소입니다.

## 새 버전 (X.Y.0)

1. **release 브랜치 따기**: main 의 최신 커밋에서 만듭니다.

   ```
   git fetch origin
   git switch --no-track -c release/0.6 origin/main
   ```

2. **버전 올리기**: 버전이 적힌 파일 5개(`package.json`, `package-lock.json`, `tauri.conf.json`, `Cargo.toml`, `Cargo.lock`)를 스크립트가 한 번에 고칩니다. 이미 그 버전이면 이 단계는 건너뜁니다. Linux 에서는 `python3` 을 씁니다.

   ```
   python scripts/release.py version 0.6.0
   git commit -am "Version 0.6.0"
   ```

3. **브랜치 push**: 태그보다 먼저 올립니다.

   ```
   git push -u origin release/0.6
   ```

4. (권장) **미리 돌려 보기**: 태그 없이 같은 검사, 빌드, 시험을 합니다. 릴리즈는 만들지 않습니다. 태그를 단 뒤에 실패하는 일을 줄입니다.

   ```
   gh workflow run release.yml --ref release/0.6 -f tag=v0.6.0
   ```

5. **태그**: 브랜치 끝 커밋에 답니다. 워크플로가 도는 동안에는 태그를 옮기지 않습니다.

   ```
   git tag v0.6.0 release/0.6
   git push origin v0.6.0
   ```

6. **초안 확인**: 워크플로가 **성공으로 끝난 뒤** [Releases](https://github.com/youngdaragon/local-ocr-translate/releases)에서 초안을 엽니다.
   - 설치 파일 3개와 `.sha256` 파일 3개가 있는지 봅니다.
   - 설치 파일을 받아 설치하고 실행해 봅니다. 자동 시험은 실제 모델과 GPU 를 쓰지 않습니다.
   - 본문을 읽고 필요하면 고칩니다. 변경 내역은 GitHub 이 병합된 PR 로 만든 것입니다.

7. **공개**: 초안을 고치는 화면에서 **Publish release** 를 누릅니다.

8. 버전을 올린 커밋과 release 브랜치에서 고친 것을 [main 에 다시 넣습니다](#고친-것을-main-에-다시-넣기).

## 고친 것을 main 에 다시 넣기

release 브랜치에서 고친 버그는 main 에도 넣습니다. 빠뜨리면 다음 버전에서 버그가 되살아납니다. release 브랜치를 통째로 병합하지 않고 필요한 커밋만 cherry-pick 합니다.

```
git fetch origin
git log --oneline --cherry-pick --right-only --no-merges origin/main...origin/release/0.6
git switch --no-track -c backport-0.6.0 origin/main
git cherry-pick -x <커밋> <커밋>
git push -u origin backport-0.6.0
```

두 번째 명령은 release 브랜치에만 있는 커밋을 보여 줍니다. 충돌을 고쳐서 넣은 커밋은 계속 나올 수 있습니다. 오래된 커밋부터 순서대로 적고, main 으로 PR 을 열어 병합합니다.

버전을 올린 커밋도 같이 넣되, main 의 버전이 이미 더 높으면 뺍니다.

## 패치 버전 (X.Y.1)

이미 공개한 버전의 버그를 고칠 때는 새 브랜치를 따지 않고 있던 release 브랜치를 이어서 씁니다. main 에 새로 들어간 기능은 섞이지 않습니다.

```
git fetch origin
git switch release/0.6
git pull --ff-only
```

1. 버그를 고쳐 커밋합니다. main 에서 이미 고쳤다면 `git cherry-pick -x <커밋>` 으로 가져옵니다.
2. `python scripts/release.py version 0.6.1` 로 버전을 올리고 커밋합니다.
3. 위 3~8번을 `v0.6.1` 로 합니다. main 에 넣을 때 쓰는 브랜치 이름도 `backport-0.6.1` 로 바꿉니다.

## 실패했을 때

- **일시적인 오류**(내려받기 실패 등): 실행 화면의 **Re-run failed jobs** 로 다시 돌립니다. 올리던 중에 끊겨 초안이 남았으면 그 초안을 먼저 지웁니다.
- **고쳐야 하는 오류**: 아직 공개하지 않은 태그는 지우고 다시 달 수 있습니다. 초안이 있으면 먼저 지웁니다. release 브랜치에서 고쳐 push 한 뒤 태그를 다시 답니다.

  ```
  git push origin --delete v0.6.0
  git tag -d v0.6.0
  ```

- **이미 공개한 버전**: 태그와 파일을 바꾸지 않습니다. 패치 버전을 새로 냅니다.
