# -*- coding: utf-8 -*-
"""生成一份“虚构示例 XML 电子发票”，仅用于演示/测试软件功能。

这不是真实发票，所有公司、号码、金额与日期均为虚构。XML 结构参考
数电票（EInvoice）的常见字段，但不代表任何官方模板或真实票据。
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "示例发票（虚构）")
EXAMPLE_NAME = "08_XML示例_星河网络_1200.00.xml"

EXAMPLE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<!-- 本文件为软件演示用虚构 XML 电子发票，不是真实票据，不能用于报销或入账。 -->
<EInvoice>
  <Header>
    <EIid>24312000000123456802</EIid>
    <EInvoiceTag>SWEI3300</EInvoiceTag>
    <Version>0.31</Version>
  </Header>
  <EInvoiceData>
    <SellerInformation>
      <SellerIdNum>91330100MA2D示例02</SellerIdNum>
      <SellerName>南京星河网络科技有限公司</SellerName>
      <SellerAddr>江苏省南京市示例路 18 号</SellerAddr>
      <SellerTelNum>025-00000000</SellerTelNum>
    </SellerInformation>
    <BuyerInformation>
      <BuyerIdNum>91330200MA2C示例01</BuyerIdNum>
      <BuyerName>宁波恒达贸易有限公司</BuyerName>
    </BuyerInformation>
    <BasicInformation>
      <TotalAmWithoutTax>1132.08</TotalAmWithoutTax>
      <TotalTaxAm>67.92</TotalTaxAm>
      <TotalTax-includedAmount>1200.00</TotalTax-includedAmount>
      <TotalTax-includedAmountInChinese>壹仟贰佰圆整</TotalTax-includedAmountInChinese>
      <Drawer>示例</Drawer>
      <RequestTime>2026-01-22 10:00:00</RequestTime>
    </BasicInformation>
    <IssuItemInformation>
      <ItemName>*信息技术服务*云存储服务费</ItemName>
      <MeaUnits>项</MeaUnits>
      <Quantity>1</Quantity>
      <UnPrice>1132.08</UnPrice>
      <Amount>1132.08</Amount>
      <TaxRate>0.06</TaxRate>
      <ComTaxAm>67.92</ComTaxAm>
      <TotaltaxIncludedAmount>1200.00</TotaltaxIncludedAmount>
      <TaxClassificationCode>1060203000000000000</TaxClassificationCode>
    </IssuItemInformation>
    <SpecificInformation/>
    <AdditionalInformation>
      <Remark>本文件为软件演示用虚构发票，不是真实票据，不能用于报销或入账。</Remark>
    </AdditionalInformation>
  </EInvoiceData>
  <TaxSupervisionInfo>
    <InvoiceNumber>24312000000123456802</InvoiceNumber>
    <IssueTime>2026-01-22</IssueTime>
    <TaxBureauCode>13100000000</TaxBureauCode>
    <TaxBureauName>国家税务总局江苏省税务局</TaxBureauName>
  </TaxSupervisionInfo>
</EInvoice>
"""


def build_example_invoice(path):
    """把虚构 XML 写入指定路径（UTF-8，无 BOM），返回写入路径。"""
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(EXAMPLE_XML)
    return path


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    target = os.path.join(OUT_DIR, EXAMPLE_NAME)
    build_example_invoice(target)
    print("generated:", target)
    print("output:", OUT_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
