# dsh_parts.rb —— 兼容 shim（合并插件）
#
# zip 版 build_from_plan.rb 会 load 同目录的这个文件；真正的构件库已经并进
# SketchUp 扩展（require 'su_parts' → DSH::SuStudio::Parts）。
# 扩展目录由桥加进 $LOAD_PATH，所以这里只要 require 就能拿到。
require 'su_parts'

DshParts = DSH::SuStudio::Parts unless defined?(DshParts)
