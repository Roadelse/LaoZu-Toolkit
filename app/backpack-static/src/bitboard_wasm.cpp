/**
 * @file 在浏览器中适配原生位板程序的输入和逐行输出。
 * < Last Update @ 2026-12-02 15:10:00 >
 * @par implement
 * 2026-12-02  通过 Worker 中的 JavaScript 回调转发搜索事件。
 */

#include <emscripten.h>
#include <sstream>
#include <streambuf>
#include <string>

#define main laozu_bitboard_main
#include "bitboard_browser.inc"
#undef main

EM_JS(void, emit_search_line, (const char* line), {
    Module["onLine"](UTF8ToString(line));
});

class BrowserOutput : public std::streambuf {
    std::string line; ///< 保存尚未遇到换行的记录。

    int_type overflow(int_type ch) override {
        if (traits_type::eq_int_type(ch, traits_type::eof())) {
            return traits_type::not_eof(ch);
        }
        const char character = traits_type::to_char_type(ch);
        if (character == '\n') {
            emit_search_line(line.c_str());
            line.clear();
        } else {
            line += character;
        }
        return ch;
    }
};

extern "C" EMSCRIPTEN_KEEPALIVE int laozu_solve(const char* problem) {
    std::ios::sync_with_stdio(false);
    std::istringstream input(problem);
    BrowserOutput output;
    auto* previous_input = std::cin.rdbuf(input.rdbuf());
    auto* previous_output = std::cout.rdbuf(&output);
    const int status = laozu_bitboard_main();
    std::cin.rdbuf(previous_input);
    std::cout.rdbuf(previous_output);
    return status;
}
