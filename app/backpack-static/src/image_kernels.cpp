#include <emscripten/emscripten.h>
#include <opencv2/imgproc.hpp>
#include <zlib.h>

extern "C" {

// JS 传入紧密排列的图像内存。OpenCV 直接写回预分配的输出区。
EMSCRIPTEN_KEEPALIVE int match_pixels(
    const void* source, int width, int height, const void* reference, int template_width,
    int template_height, int type, int method, const void* mask, int mask_type, float* result
) {
    cv::Mat image(height, width, type, const_cast<void*>(source));
    cv::Mat needle(template_height, template_width, type, const_cast<void*>(reference));
    cv::Mat output(height - template_height + 1, width - template_width + 1, CV_32FC1, result);
    if (mask) {
        cv::Mat weight(template_height, template_width, mask_type, const_cast<void*>(mask));
        cv::matchTemplate(image, needle, output, method, weight);
    } else {
        cv::matchTemplate(image, needle, output, method);
    }
    return 0;
}

EMSCRIPTEN_KEEPALIVE int resize_pixels(
    const void* source, int width, int height, int type, void* result, int new_width,
    int new_height, int method, double factor
) {
    cv::Mat image(height, width, type, const_cast<void*>(source));
    cv::Mat output(new_height, new_width, type, result);
    if (factor > 0) {
        cv::resize(image, output, {}, factor, factor, method);
    } else {
        cv::resize(image, output, {new_width, new_height}, 0., 0., method);
    }
    return 0;
}

EMSCRIPTEN_KEEPALIVE int inflate_blob(const unsigned char* input, int length, unsigned char* output, int expected) {
    uLongf size = static_cast<uLongf>(expected);
    const int status = uncompress(output, &size, input, static_cast<uLong>(length));
    return status == Z_OK && size == static_cast<uLongf>(expected);
}

EMSCRIPTEN_KEEPALIVE void rgb_to_lab(const float* input, int width, int height, float* result) {
    cv::Mat rgb(height, width, CV_32FC3, const_cast<float*>(input));
    cv::Mat lab(height, width, CV_32FC3, result);
    cv::cvtColor(rgb, lab, cv::COLOR_RGB2Lab);
}

}
